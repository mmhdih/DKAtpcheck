"""
app.py
-------
FastAPI application exposing the ATP Analyzer as a REST API.

Endpoints:
    GET  /api/v1/health                        liveness check
    GET  /api/v1/config                        UI-facing defaults (tolerance presets, limits)
    GET  /api/v1/field-names                    current raw column names (with saved overrides)
    POST /api/v1/field-names                    save raw-column-name overrides (Settings panel)
    POST /api/v1/field-names/reset              revert raw column names to built-in defaults
    GET  /api/v1/bullion-defaults               categories pre-selected as Bullion (with saved changes)
    POST /api/v1/bullion-defaults               save the default Bullion categories (Settings panel)
    POST /api/v1/bullion-defaults/reset         revert default Bullion categories to built-in list
    POST /api/v1/sold-data/categories           distinct category_name_fa values in a Sold_Data file
    POST /api/v1/calculate                      run the full ATP pipeline on two uploaded files
    GET  /api/v1/download/summary/{result_id}       Summary.xlsx
    GET  /api/v1/download/missing/{result_id}       ATP_DKPC.xlsx
    GET  /api/v1/download/tail-summary/{result_id}  Tail_Summary.xlsx
    GET  /api/v1/download/tail-dkp-list/{result_id} Tail_DKP_List.xlsx
    GET  /api/v1/download/seller-zip/{result_id}    ATP_DKPC_by_Seller.zip (opt-in)
    GET  /api/v1/download/seller-tail-summary/{result_id}  Seller_Tail_Summary.xlsx
    GET  /api/v1/download/seller-tail-dkp-list/{result_id} Seller_Tail_DKP_List.xlsx
    GET  /api/v1/download/seller-tail-zip/{result_id}      Seller_Tail_DKP_List_by_Seller.zip (opt-in)
    GET  /api/v1/templates/live-data            Live_Data_Template.xlsx
    GET  /api/v1/templates/sold-data            Sold_Data_Template.xlsx

This module intentionally contains no business logic — it validates
HTTP-level concerns (file size, presence of both files) and delegates
everything else to excel_loader / atp_engine / tail_classifier /
summary_generator / missing_generator / tail_summary_generator /
seller_export / templates.
"""
from __future__ import annotations

import io

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from .atp_engine import ATPEngine, ATPIndex, ATPResult, assign_bucket, attach_dkp_names
from .bullion_defaults import (
    get_default_bullion_categories,
    reset_default_bullion_categories,
    save_default_bullion_categories,
)
from .config import CanonicalColumns, CategoryBucket, TailClassification, VolumeMetric, get_settings
from .excel_loader import ExcelValidationError, load_live_data, load_sold_data
from .field_names import DEFAULT_FIELD_NAMES, FIELD_LABELS, get_field_names, reset_field_names, save_field_names
from .missing_generator import build_missing, missing_to_excel_bytes
from .models import (
    BullionDefaultsResponse,
    BullionDefaultsUpdateRequest,
    CalculationMeta,
    CalculationResponse,
    CategoryListResponse,
    ErrorResponse,
    FieldNameItem,
    FieldNamesResponse,
    FieldNamesUpdateRequest,
    MissingRow,
    SummaryRow,
    TailSummaryRow,
)
from .report_labels import STATUS_COLUMN, STATUS_UNAVAILABLE
from .seller_export import build_seller_missing_zip
from .summary_generator import build_summary, summary_to_excel_bytes
from .tail_classifier import assign_dkp_volume, assign_volume, classify_tails, classify_tails_per_seller
from .tail_summary_generator import (
    build_tail_dkp_list,
    build_tail_dkp_zip,
    build_tail_summary,
    tail_dkp_list_to_excel_bytes,
    tail_summary_to_excel_bytes,
)
from .templates import build_live_data_template_bytes, build_sold_data_template_bytes
from .utils import ResultCache, get_logger, timer

settings = get_settings()
logger = get_logger(__name__)

app = FastAPI(title=settings.app_name, version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allow_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_cache = ResultCache(
    ttl_seconds=settings.result_cache_ttl_seconds,
    max_entries=settings.result_cache_max_entries,
)

_MISSING_PREVIEW_ROWS = 200


async def _read_upload_within_limit(upload: UploadFile, *, label: str) -> bytes:
    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    data = await upload.read()
    if len(data) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"{label} exceeds the {settings.max_upload_size_mb}MB upload limit.",
        )
    if not data:
        raise HTTPException(status_code=400, detail=f"{label} is empty.")
    return data


@app.get(f"{settings.api_v1_prefix}/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get(f"{settings.api_v1_prefix}/config")
def public_config() -> dict:
    """Defaults the frontend should use instead of hardcoding them itself."""
    return {
        "tolerance_presets": settings.tolerance_presets,
        "default_tolerance_pct": settings.default_tolerance_pct,
        "max_upload_size_mb": settings.max_upload_size_mb,
        "tail_badges": list(TailClassification.ALL),
        "volume_metrics": [
            {"key": key, "label": VolumeMetric.LABELS[key]} for key in VolumeMetric.ALL
        ],
        "default_volume_metric": VolumeMetric.DEFAULT,
    }


def _with_per_seller_badges(results_df, seller_tail_by_dkp):
    """
    Swap a results frame's marketplace-wide `tail_badge` for the
    per-seller-ranked badge of the same (seller, DKP). Works for both the
    DKPC-level and DKP-level frames — the badge is a DKP-level concept, so
    every DKPC under one DKP inherits that DKP's badge. An unbadged DKP
    (zero/blank forecast volume) stays unbadged (NaN) after the left join.
    """
    return results_df.drop(columns=[CanonicalColumns.TAIL_BADGE]).merge(
        seller_tail_by_dkp, on=[CanonicalColumns.SELLER_KEY, CanonicalColumns.DKP], how="left"
    )


def _field_names_response() -> FieldNamesResponse:
    current = get_field_names()
    return FieldNamesResponse(
        fields=[
            FieldNameItem(key=key, label=FIELD_LABELS[key], value=current[key], default=default)
            for key, default in DEFAULT_FIELD_NAMES.items()
        ]
    )


@app.get(f"{settings.api_v1_prefix}/field-names", response_model=FieldNamesResponse)
def get_field_name_settings() -> FieldNamesResponse:
    """Current raw column names expected per file, including any saved overrides."""
    return _field_names_response()


@app.post(f"{settings.api_v1_prefix}/field-names", response_model=FieldNamesResponse)
def update_field_name_settings(payload: FieldNamesUpdateRequest) -> FieldNamesResponse:
    """Save field-name overrides (e.g. a seller renamed a column) to local storage."""
    unknown = set(payload.values) - set(DEFAULT_FIELD_NAMES)
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown field-name key(s): {sorted(unknown)}")
    save_field_names(payload.values)
    return _field_names_response()


@app.post(f"{settings.api_v1_prefix}/field-names/reset", response_model=FieldNamesResponse)
def reset_field_name_settings() -> FieldNamesResponse:
    """Revert every field name to its built-in default."""
    reset_field_names()
    return _field_names_response()


def _bullion_defaults_response(categories: list[str]) -> BullionDefaultsResponse:
    return BullionDefaultsResponse(
        categories=categories,
        builtin_default=list(CategoryBucket.DEFAULT_BULLION_CATEGORIES),
    )


@app.get(f"{settings.api_v1_prefix}/bullion-defaults", response_model=BullionDefaultsResponse)
def get_bullion_defaults() -> BullionDefaultsResponse:
    """Categories pre-selected as Bullion in the UI, including any saved changes."""
    return _bullion_defaults_response(get_default_bullion_categories())


@app.post(f"{settings.api_v1_prefix}/bullion-defaults", response_model=BullionDefaultsResponse)
def update_bullion_defaults(payload: BullionDefaultsUpdateRequest) -> BullionDefaultsResponse:
    """Replace the default Bullion categories, persisted to local storage."""
    return _bullion_defaults_response(save_default_bullion_categories(payload.categories))


@app.post(f"{settings.api_v1_prefix}/bullion-defaults/reset", response_model=BullionDefaultsResponse)
def reset_bullion_defaults() -> BullionDefaultsResponse:
    """Revert the default Bullion categories to the built-in list."""
    return _bullion_defaults_response(reset_default_bullion_categories())


@app.post(
    f"{settings.api_v1_prefix}/sold-data/categories",
    response_model=CategoryListResponse,
    responses={400: {"model": ErrorResponse}, 413: {"model": ErrorResponse}},
)
async def sold_data_categories(
    sold_file: UploadFile = File(..., description="Sold_Data.xlsx or .csv"),
) -> CategoryListResponse:
    sold_bytes = await _read_upload_within_limit(sold_file, label="Sold_Data file")
    try:
        # Listing categories doesn't rank anything, so neither volume column is required.
        sold_result = load_sold_data(
            io.BytesIO(sold_bytes), filename=sold_file.filename, volume_metric=None
        )
    except ExcelValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    categories = sorted({c for c in sold_result.df[CanonicalColumns.CATEGORY] if c})
    return CategoryListResponse(
        categories=categories,
        available_volume_metrics=sold_result.available_volume_metrics,
    )


@app.post(
    f"{settings.api_v1_prefix}/calculate",
    response_model=CalculationResponse,
    responses={400: {"model": ErrorResponse}, 413: {"model": ErrorResponse}},
)
async def calculate(
    live_file: UploadFile = File(..., description="Live_Data.xlsx or .csv"),
    sold_file: UploadFile = File(..., description="Sold_Data.xlsx or .csv"),
    tolerance_pct: float = Form(..., ge=0, description="Weight tolerance percentage"),
    bullion_categories: list[str] = Form(
        default_factory=list, description="category_name_fa values to treat as Bullion"
    ),
    tail_badges: list[str] = Form(
        default_factory=lambda: list(TailClassification.ALL),
        description="Which ST/MT/LT Item-Tail badges to include",
    ),
    volume_metric: str = Form(
        VolumeMetric.DEFAULT,
        description="Sales volume the ST/MT/LT ranking uses: 'net_item' (sum_net_item_fcast) or 'nmv' (sum_nmv_fcast)",
    ),
    generate_seller_zip: bool = Form(False, description="Also build the per-seller NOT-ATP ZIP export"),
    generate_seller_tail_zip: bool = Form(
        False,
        description="Also build the per-seller ZIP export of the standalone Per-Seller Item-Tail tab",
    ),
) -> CalculationResponse:
    if tolerance_pct > 100:
        raise HTTPException(status_code=400, detail="tolerance_pct above 100 is almost certainly a mistake.")

    # An empty/omitted selection is indistinguishable over multipart form
    # encoding (an empty list produces zero repeated fields, same as never
    # sending the field at all) — both are treated as "no filter" (all
    # three badges), which is also the safer default if a UI multiselect
    # is accidentally cleared.
    selected_badges = set(tail_badges) if tail_badges else set(TailClassification.ALL)
    unknown_badges = selected_badges - set(TailClassification.ALL)
    if unknown_badges:
        raise HTTPException(status_code=400, detail=f"Unknown tail_badges: {sorted(unknown_badges)}")

    if volume_metric not in VolumeMetric.ALL:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown volume_metric '{volume_metric}'. Expected one of {list(VolumeMetric.ALL)}.",
        )

    live_bytes = await _read_upload_within_limit(live_file, label="Live_Data file")
    sold_bytes = await _read_upload_within_limit(sold_file, label="Sold_Data file")

    with timer() as t:
        try:
            live_result = load_live_data(io.BytesIO(live_bytes), filename=live_file.filename)
            sold_result = load_sold_data(
                io.BytesIO(sold_bytes), filename=sold_file.filename, volume_metric=volume_metric
            )
        except ExcelValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        # Every ranking below (marketplace-wide and per-seller ST/MT/LT) and
        # the per-seller export ordering read this one `volume` column.
        sold_df = assign_volume(sold_result.df, volume_metric)
        # Each (seller, DKP)'s total sales, from the full file (before any
        # badge filter): what the ST/MT/LT item lists are sorted by.
        sold_df = assign_dkp_volume(sold_df)

        # Bucket must be assigned before tail classification: ST/MT/LT is
        # ranked separately within each bucket, so a DKP's badge never
        # depends on volume in the other bucket.
        sold_df = assign_bucket(sold_df, bullion_categories=set(bullion_categories))

        # Product names (from Sold_Data's name column) ride along from here
        # so every DKP-bearing report can show them.
        sold_df = attach_dkp_names(sold_df)

        # Per-seller ranking is computed on the FULL bucketed universe (a
        # seller's own Pareto curve must reflect their true sales mix, not
        # whatever the marketplace-wide tail_badges filter below happens
        # to keep) — it's an independent classification, not a variant of
        # the marketplace-wide one merged into sold_df.
        seller_tail_by_dkp = classify_tails_per_seller(sold_df)

        tail_by_dkp = classify_tails(sold_df)
        sold_df = sold_df.merge(
            tail_by_dkp, on=[CanonicalColumns.SELLER_KEY, CanonicalColumns.DKP], how="left"
        )

        if selected_badges != set(TailClassification.ALL):
            sold_df = sold_df[sold_df[CanonicalColumns.TAIL_BADGE].isin(selected_badges)].reset_index(
                drop=True
            )

        index = ATPIndex.build(live_result.df)
        engine = ATPEngine(index=index, tolerance_pct=tolerance_pct)
        atp_result = engine.compute(sold_df)

        summary_df = build_summary(atp_result)
        tail_summary_df = build_tail_summary(atp_result)
        tail_dkp_list_df = build_tail_dkp_list(atp_result)

        # Per-seller-ranked view of the same rows (so it respects the same
        # marketplace-wide tail_badges filter and ATP outcome as every
        # other tab), with the tail_badge column swapped for the
        # per-seller-ranked badge instead of the marketplace-wide one.
        # Feeds both the standalone "Per-Seller Item-Tail" tab (DKP level)
        # and the "Seller ATP DKPC" tab (DKPC level).
        seller_scoped_result = ATPResult(
            dkpc_results=_with_per_seller_badges(atp_result.dkpc_results, seller_tail_by_dkp),
            dkp_results=_with_per_seller_badges(atp_result.dkp_results, seller_tail_by_dkp),
        )
        seller_tail_summary_df = build_tail_summary(seller_scoped_result)
        seller_tail_dkp_list_df = build_tail_dkp_list(seller_scoped_result)

        missing_df = build_missing(seller_scoped_result)
        seller_zip_bytes = (
            build_seller_missing_zip(seller_scoped_result) if generate_seller_zip else None
        )
        seller_tail_zip_bytes = (
            build_tail_dkp_zip(seller_scoped_result) if generate_seller_tail_zip else None
        )

    result_id = _cache.put(
        summary_df=summary_df,
        missing_df=missing_df,
        tail_summary_df=tail_summary_df,
        tail_dkp_list_df=tail_dkp_list_df,
        seller_tail_summary_df=seller_tail_summary_df,
        seller_tail_dkp_list_df=seller_tail_dkp_list_df,
        seller_zip_bytes=seller_zip_bytes,
        seller_tail_zip_bytes=seller_tail_zip_bytes,
    )

    warnings = live_result.warnings + sold_result.warnings
    meta = CalculationMeta(
        live_rows_loaded=len(live_result.df),
        sold_rows_loaded=len(sold_result.df),
        unique_sellers=len(index.dkpc_by_seller),
        sold_dkpc_unique=len(atp_result.dkpc_results),
        sold_dkp_unique=len(atp_result.dkp_results),
        sold_weight_unresolved_count=int(atp_result.dkpc_results["weight"].isna().sum()),
        tolerance_pct=tolerance_pct,
        bullion_categories_selected=bullion_categories,
        tail_badges_selected=sorted(selected_badges),
        volume_metric=volume_metric,
        seller_zip_generated=seller_zip_bytes is not None,
        seller_tail_zip_generated=seller_tail_zip_bytes is not None,
        execution_seconds=round(t["seconds"], 3),
        warnings=warnings,
    )

    logger.info(
        "Calculation %s complete in %.3fs (live=%d, sold=%d, sellers=%d).",
        result_id, t["seconds"], meta.live_rows_loaded, meta.sold_rows_loaded, meta.unique_sellers,
    )

    return CalculationResponse(
        result_id=result_id,
        summary=[
            SummaryRow(
                seller_id=seller_id,
                seller=seller,
                dkpc_atp_pct_bullion=dkpc_b,
                dkp_atp_pct_bullion=dkp_b,
                dkpc_atp_pct_jewelry=dkpc_j,
                dkp_atp_pct_jewelry=dkp_j,
            )
            for seller_id, seller, dkpc_b, dkp_b, dkpc_j, dkp_j in zip(
                summary_df["Seller ID"], summary_df["Seller"],
                summary_df["DKPC ATP % (Bullion)"], summary_df["DKP ATP % (Bullion)"],
                summary_df["DKPC ATP % (Jewelry)"], summary_df["DKP ATP % (Jewelry)"],
            )
        ],
        missing_preview=[
            MissingRow(
                seller_id=sid, seller=s, dkp=dkp, dkp_name=name, dkpc=dkpc,
                category=cat, bucket=bkt, tail_badge=badge, status=status,
            )
            for sid, s, dkp, name, dkpc, cat, bkt, badge, status in zip(
                *(
                    missing_df[column].head(_MISSING_PREVIEW_ROWS)
                    for column in (
                        "Seller ID", "Seller", "DKP", "DKP Name", "DKPC",
                        "Category", "Bucket", "Tail Badge", "Status",
                    )
                )
            )
        ],
        missing_total_count=len(missing_df),
        missing_unavailable_count=int((missing_df[STATUS_COLUMN] == STATUS_UNAVAILABLE).sum()),
        tail_summary=[
            TailSummaryRow(
                seller_id=sid, seller=s,
                st_available=st_a, st_unavailable=st_u,
                mt_available=mt_a, mt_unavailable=mt_u,
                lt_available=lt_a, lt_unavailable=lt_u,
            )
            for sid, s, st_a, st_u, mt_a, mt_u, lt_a, lt_u in zip(
                tail_summary_df["Seller ID"], tail_summary_df["Seller"],
                tail_summary_df["ST Available"], tail_summary_df["ST Unavailable"],
                tail_summary_df["MT Available"], tail_summary_df["MT Unavailable"],
                tail_summary_df["LT Available"], tail_summary_df["LT Unavailable"],
            )
        ],
        seller_tail_summary=[
            TailSummaryRow(
                seller_id=sid, seller=s,
                st_available=st_a, st_unavailable=st_u,
                mt_available=mt_a, mt_unavailable=mt_u,
                lt_available=lt_a, lt_unavailable=lt_u,
            )
            for sid, s, st_a, st_u, mt_a, mt_u, lt_a, lt_u in zip(
                seller_tail_summary_df["Seller ID"], seller_tail_summary_df["Seller"],
                seller_tail_summary_df["ST Available"], seller_tail_summary_df["ST Unavailable"],
                seller_tail_summary_df["MT Available"], seller_tail_summary_df["MT Unavailable"],
                seller_tail_summary_df["LT Available"], seller_tail_summary_df["LT Unavailable"],
            )
        ],
        meta=meta,
    )


def _get_cache_entry_or_404(result_id: str):
    entry = _cache.get(result_id)
    if entry is None:
        raise HTTPException(
            status_code=404,
            detail="Result not found. It may have expired — please run the calculation again.",
        )
    return entry


@app.get(f"{settings.api_v1_prefix}/download/summary/{{result_id}}")
def download_summary(result_id: str) -> StreamingResponse:
    entry = _get_cache_entry_or_404(result_id)
    xlsx_bytes = summary_to_excel_bytes(entry.summary_df)
    return StreamingResponse(
        io.BytesIO(xlsx_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=Summary.xlsx"},
    )


@app.get(f"{settings.api_v1_prefix}/download/missing/{{result_id}}")
def download_missing(result_id: str) -> StreamingResponse:
    entry = _get_cache_entry_or_404(result_id)
    xlsx_bytes = missing_to_excel_bytes(entry.missing_df)
    return StreamingResponse(
        io.BytesIO(xlsx_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=ATP_DKPC.xlsx"},
    )


@app.get(f"{settings.api_v1_prefix}/download/tail-summary/{{result_id}}")
def download_tail_summary(result_id: str) -> StreamingResponse:
    entry = _get_cache_entry_or_404(result_id)
    xlsx_bytes = tail_summary_to_excel_bytes(entry.tail_summary_df)
    return StreamingResponse(
        io.BytesIO(xlsx_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=Tail_Summary.xlsx"},
    )


@app.get(f"{settings.api_v1_prefix}/download/tail-dkp-list/{{result_id}}")
def download_tail_dkp_list(result_id: str) -> StreamingResponse:
    entry = _get_cache_entry_or_404(result_id)
    xlsx_bytes = tail_dkp_list_to_excel_bytes(entry.tail_dkp_list_df)
    return StreamingResponse(
        io.BytesIO(xlsx_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=Tail_DKP_List.xlsx"},
    )


@app.get(f"{settings.api_v1_prefix}/download/seller-zip/{{result_id}}")
def download_seller_zip(result_id: str) -> StreamingResponse:
    entry = _get_cache_entry_or_404(result_id)
    if entry.seller_zip_bytes is None:
        raise HTTPException(
            status_code=400,
            detail=(
                "Seller ZIP export was not generated for this result. "
                "Re-run the calculation with 'generate_seller_zip' enabled."
            ),
        )
    return StreamingResponse(
        io.BytesIO(entry.seller_zip_bytes),
        media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=ATP_DKPC_by_Seller.zip"},
    )


@app.get(f"{settings.api_v1_prefix}/download/seller-tail-summary/{{result_id}}")
def download_seller_tail_summary(result_id: str) -> StreamingResponse:
    entry = _get_cache_entry_or_404(result_id)
    xlsx_bytes = tail_summary_to_excel_bytes(entry.seller_tail_summary_df)
    return StreamingResponse(
        io.BytesIO(xlsx_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=Seller_Tail_Summary.xlsx"},
    )


@app.get(f"{settings.api_v1_prefix}/download/seller-tail-dkp-list/{{result_id}}")
def download_seller_tail_dkp_list(result_id: str) -> StreamingResponse:
    entry = _get_cache_entry_or_404(result_id)
    xlsx_bytes = tail_dkp_list_to_excel_bytes(entry.seller_tail_dkp_list_df)
    return StreamingResponse(
        io.BytesIO(xlsx_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=Seller_Tail_DKP_List.xlsx"},
    )


@app.get(f"{settings.api_v1_prefix}/download/seller-tail-zip/{{result_id}}")
def download_seller_tail_zip(result_id: str) -> StreamingResponse:
    entry = _get_cache_entry_or_404(result_id)
    if entry.seller_tail_zip_bytes is None:
        raise HTTPException(
            status_code=400,
            detail=(
                "Per-Seller Item-Tail ZIP export was not generated for this result. "
                "Re-run the calculation with 'generate_seller_tail_zip' enabled."
            ),
        )
    return StreamingResponse(
        io.BytesIO(entry.seller_tail_zip_bytes),
        media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=Seller_Tail_DKP_List_by_Seller.zip"},
    )


@app.get(f"{settings.api_v1_prefix}/templates/live-data")
def download_live_data_template() -> StreamingResponse:
    return StreamingResponse(
        io.BytesIO(build_live_data_template_bytes()),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=Live_Data_Template.xlsx"},
    )


@app.get(f"{settings.api_v1_prefix}/templates/sold-data")
def download_sold_data_template() -> StreamingResponse:
    return StreamingResponse(
        io.BytesIO(build_sold_data_template_bytes()),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=Sold_Data_Template.xlsx"},
    )
