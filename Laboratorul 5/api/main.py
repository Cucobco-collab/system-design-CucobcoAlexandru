from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field


def to_camel(string: str) -> str:
    parts = string.split("_")
    return parts[0] + "".join(word.capitalize() for word in parts[1:])


class ApiModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
    )


class FreshnessStatus(str, Enum):
    fresh = "fresh"
    stale = "stale"
    unavailable = "unavailable"


class StockSort(str, Enum):
    trending = "trending"
    symbol = "symbol"
    price_change_percent = "priceChangePercent"


class ErrorDetail(ApiModel):
    field: str = Field(..., examples=["limit"])
    issue: str = Field(..., examples=["must be less than or equal to 50"])


class ErrorBody(ApiModel):
    code: str = Field(..., examples=["INVALID_PARAMETER"])
    message: str = Field(..., examples=["Parametrul 'limit' trebuie să fie între 1 și 50."])
    details: List[ErrorDetail] = Field(default_factory=list)
    request_id: str = Field(..., examples=["req_01J9X7K2M4"])


class ErrorResponse(ApiModel):
    error: ErrorBody


class PageInfo(ApiModel):
    limit: int = Field(..., ge=1, le=365, examples=[20])
    next_cursor: Optional[str] = Field(None, examples=["eyJvZmZzZXQiOjIwfQ=="])
    has_more: bool = Field(..., examples=[True])


class PriceSummary(ApiModel):
    price: Optional[Decimal] = Field(None, examples=["227.45"])
    previous_close: Optional[Decimal] = Field(None, examples=["223.10"])
    price_change: Optional[Decimal] = Field(None, examples=["4.35"])
    price_change_percent: Optional[Decimal] = Field(None, examples=["1.95"])
    currency: str = Field(..., examples=["USD"])
    source_timestamp: Optional[datetime] = Field(None, examples=["2026-04-14T14:25:00Z"])
    freshness_status: FreshnessStatus = Field(..., examples=["fresh"])


class StockSummary(ApiModel):
    symbol: str = Field(..., examples=["AAPL"])
    company_name: str = Field(..., examples=["Apple Inc."])
    exchange: str = Field(..., examples=["NASDAQ"])
    sector: str = Field(..., examples=["Technology"])
    active: bool = Field(..., examples=[True])
    price_summary: PriceSummary


class StockListResponse(ApiModel):
    items: List[StockSummary]
    page: PageInfo


class MarketOverviewResponse(ApiModel):
    as_of: datetime = Field(..., examples=["2026-04-14T14:26:00Z"])
    total_active_stocks: int = Field(..., examples=[120])
    advancers: int = Field(..., examples=[74])
    decliners: int = Field(..., examples=[41])
    unchanged: int = Field(..., examples=[5])
    trending: List[StockSummary]


class StockDetailResponse(ApiModel):
    symbol: str = Field(..., examples=["AAPL"])
    company_name: str = Field(..., examples=["Apple Inc."])
    exchange: str = Field(..., examples=["NASDAQ"])
    sector: str = Field(..., examples=["Technology"])
    currency: str = Field(..., examples=["USD"])
    active: bool = Field(..., examples=[True])
    volume: Optional[int] = Field(None, examples=[48210340])
    price_summary: PriceSummary


class DailyPriceBar(ApiModel):
    trading_date: date = Field(..., examples=["2026-04-13"])
    open_price: Decimal = Field(..., examples=["221.80"])
    high_price: Decimal = Field(..., examples=["224.50"])
    low_price: Decimal = Field(..., examples=["220.90"])
    close_price: Decimal = Field(..., examples=["223.10"])
    volume: int = Field(..., examples=[44120500])
    source_timestamp: datetime = Field(..., examples=["2026-04-13T20:05:00Z"])


class StockHistoryResponse(ApiModel):
    symbol: str = Field(..., examples=["AAPL"])
    currency: str = Field(..., examples=["USD"])
    items: List[DailyPriceBar]
    page: PageInfo


class WatchlistItemResponse(ApiModel):
    symbol: str = Field(..., examples=["AAPL"])
    company_name: str = Field(..., examples=["Apple Inc."])
    added_at: datetime = Field(..., examples=["2026-04-14T14:27:12Z"])
    price_summary: PriceSummary


class WatchlistResponse(ApiModel):
    items: List[WatchlistItemResponse]
    total_items: int = Field(..., examples=[1])
    page: PageInfo


class AddWatchlistItemRequest(ApiModel):
    symbol: str = Field(
        ...,
        min_length=1,
        max_length=12,
        pattern=r"^[A-Z0-9.\-]+$",
        description="Simbolul bursier al acțiunii de adăugat în Watchlist.",
        examples=["AAPL"],
    )


app = FastAPI(
    title="Personal Investment Dashboard API",
    version="1.0.0",
    description=(
        "API HTTP v1 pentru Personal Investment Dashboard (Laboratorul 5). "
        "Acoperă consultarea pieței, acțiuni în tendințe, filtrare/căutare, "
        "detalii acțiune + istoric zilnic și gestionarea unui Watchlist privat."
    ),
)

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user_id(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> str:
    """Stub de autentificare: extrage identitatea externă a utilizatorului din JWT."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Autentificare necesară (Bearer token lipsă sau invalid).",
        )
    # STUB: în producție se validează semnătura JWT și se extrage claim-ul `sub`.
    return "usr_ext_98421"


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    details = [
        ErrorDetail(
            field=".".join(str(loc) for loc in err["loc"] if loc != "body"),
            issue=err["msg"],
        )
        for err in exc.errors()
    ]
    payload = ErrorResponse(
        error=ErrorBody(
            code="INVALID_INPUT",
            message="Cererea conține parametri sau câmpuri invalide.",
            details=details,
            request_id=request.headers.get("X-Request-Id", "req_stub_validation"),
        )
    )
    return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=payload.model_dump(by_alias=True))


COMMON_ERROR_RESPONSES = {
    400: {"model": ErrorResponse, "description": "Date de intrare invalide"},
    429: {"model": ErrorResponse, "description": "Limită de frecvență depășită (Retry-After)"},
    503: {"model": ErrorResponse, "description": "Serviciu temporar indisponibil"},
}

AUTH_ERROR_RESPONSES = {
    **COMMON_ERROR_RESPONSES,
    401: {"model": ErrorResponse, "description": "Neautentificat"},
    403: {"model": ErrorResponse, "description": "Acces interzis la resursa altui utilizator"},
}


@app.get(
    "/api/v1/market/overview",
    response_model=MarketOverviewResponse,
    responses=COMMON_ERROR_RESPONSES,
    tags=["Market"],
    summary="Consultare generală a pieței și top acțiuni în tendințe",
)
async def get_market_overview(
    trending_limit: int = Query(5, alias="trendingLimit", ge=1, le=20, description="Număr de acțiuni în tendințe."),
) -> MarketOverviewResponse:
    """STUB: returnează sumarul pieței și lista scurtă de acțiuni în tendințe."""
    return MarketOverviewResponse(
        as_of=datetime(2026, 4, 14, 14, 26, 0),
        total_active_stocks=120,
        advancers=74,
        decliners=41,
        unchanged=5,
        trending=[
            StockSummary(
                symbol="AAPL",
                company_name="Apple Inc.",
                exchange="NASDAQ",
                sector="Technology",
                active=True,
                price_summary=PriceSummary(
                    price=Decimal("227.45"),
                    previous_close=Decimal("223.10"),
                    price_change=Decimal("4.35"),
                    price_change_percent=Decimal("1.95"),
                    currency="USD",
                    source_timestamp=datetime(2026, 4, 14, 14, 25, 0),
                    freshness_status=FreshnessStatus.fresh,
                ),
            )
        ][:trending_limit],
    )


@app.get(
    "/api/v1/stocks",
    response_model=StockListResponse,
    responses=COMMON_ERROR_RESPONSES,
    tags=["Stocks"],
    summary="Listează, filtrează, caută sau ordonează acțiunile (inclusiv trending)",
)
async def list_stocks(
    q: Optional[str] = Query(None, min_length=1, max_length=60, description="Căutare după simbol sau nume companie."),
    sector: Optional[str] = Query(None, max_length=50, description="Filtrare după sector (ex. Technology)."),
    exchange: Optional[str] = Query(None, max_length=20, description="Filtrare după bursă (ex. NASDAQ)."),
    sort: StockSort = Query(StockSort.trending, description="Criteriu de ordonare."),
    limit: int = Query(20, ge=1, le=50, description="Dimensiunea paginii (1..50)."),
    cursor: Optional[str] = Query(None, description="Cursor opac pentru pagina următoare."),
) -> StockListResponse:
    """STUB: returnează o pagină de acțiuni filtrate/căutate sau listă goală."""
    if q and q.upper() == "ZZZZ":
        return StockListResponse(
            items=[],
            page=PageInfo(limit=limit, next_cursor=None, has_more=False),
        )
    return StockListResponse(
        items=[
            StockSummary(
                symbol="AAPL",
                company_name="Apple Inc.",
                exchange=exchange or "NASDAQ",
                sector=sector or "Technology",
                active=True,
                price_summary=PriceSummary(
                    price=Decimal("227.45"),
                    previous_close=Decimal("223.10"),
                    price_change=Decimal("4.35"),
                    price_change_percent=Decimal("1.95"),
                    currency="USD",
                    source_timestamp=datetime(2026, 4, 14, 14, 25, 0),
                    freshness_status=FreshnessStatus.fresh,
                ),
            )
        ],
        page=PageInfo(limit=limit, next_cursor="eyJvZmZzZXQiOjIwfQ==", has_more=True),
    )


@app.get(
    "/api/v1/stocks/{symbol}",
    response_model=StockDetailResponse,
    responses={**COMMON_ERROR_RESPONSES, 404: {"model": ErrorResponse, "description": "Acțiunea nu există"}},
    tags=["Stocks"],
    summary="Detaliile unei acțiuni și cel mai recent preț acceptat",
)
async def get_stock_detail(
    symbol: str = Path(..., min_length=1, max_length=12, pattern=r"^[A-Z0-9.\-]+$", examples=["AAPL"]),
) -> StockDetailResponse:
    """STUB: returnează detaliile și cel mai recent preț acceptat pentru simbolul cerut."""
    return StockDetailResponse(
        symbol=symbol,
        company_name="Apple Inc.",
        exchange="NASDAQ",
        sector="Technology",
        currency="USD",
        active=True,
        volume=48210340,
        price_summary=PriceSummary(
            price=Decimal("227.45"),
            previous_close=Decimal("223.10"),
            price_change=Decimal("4.35"),
            price_change_percent=Decimal("1.95"),
            currency="USD",
            source_timestamp=datetime(2026, 4, 14, 14, 25, 0),
            freshness_status=FreshnessStatus.fresh,
        ),
    )


@app.get(
    "/api/v1/stocks/{symbol}/history",
    response_model=StockHistoryResponse,
    responses={**COMMON_ERROR_RESPONSES, 404: {"model": ErrorResponse, "description": "Acțiunea nu există"}},
    tags=["Stocks"],
    summary="Istoricul zilnic al prețurilor pentru o acțiune",
)
async def get_stock_history(
    symbol: str = Path(..., min_length=1, max_length=12, pattern=r"^[A-Z0-9.\-]+$", examples=["AAPL"]),
    from_date: Optional[date] = Query(None, alias="from", description="Data de început (YYYY-MM-DD)."),
    to_date: Optional[date] = Query(None, alias="to", description="Data de sfârșit (YYYY-MM-DD)."),
    limit: int = Query(30, ge=1, le=365, description="Număr maxim de bare zilnice (1..365)."),
    cursor: Optional[str] = Query(None, description="Cursor opac pentru pagina următoare."),
) -> StockHistoryResponse:
    """STUB: returnează barele zilnice OHLCV în ordine descrescătoare după tradingDate."""
    return StockHistoryResponse(
        symbol=symbol,
        currency="USD",
        items=[
            DailyPriceBar(
                trading_date=date(2026, 4, 13),
                open_price=Decimal("221.80"),
                high_price=Decimal("224.50"),
                low_price=Decimal("220.90"),
                close_price=Decimal("223.10"),
                volume=44120500,
                source_timestamp=datetime(2026, 4, 13, 20, 5, 0),
            )
        ],
        page=PageInfo(limit=limit, next_cursor=None, has_more=False),
    )


@app.get(
    "/api/v1/watchlist",
    response_model=WatchlistResponse,
    responses=AUTH_ERROR_RESPONSES,
    tags=["Watchlist"],
    summary="Citește Watchlist-ul privat al utilizatorului autentificat",
)
async def get_watchlist(
    limit: int = Query(20, ge=1, le=50, description="Dimensiunea paginii (1..50)."),
    cursor: Optional[str] = Query(None, description="Cursor opac pentru pagina următoare."),
    user_id: str = Depends(get_current_user_id),
) -> WatchlistResponse:
    """STUB: returnează elementele din Watchlist-ul utilizatorului autentificat (`user_id`)."""
    _ = user_id
    return WatchlistResponse(
        items=[
            WatchlistItemResponse(
                symbol="AAPL",
                company_name="Apple Inc.",
                added_at=datetime(2026, 4, 14, 14, 27, 12),
                price_summary=PriceSummary(
                    price=Decimal("227.45"),
                    previous_close=Decimal("223.10"),
                    price_change=Decimal("4.35"),
                    price_change_percent=Decimal("1.95"),
                    currency="USD",
                    source_timestamp=datetime(2026, 4, 14, 14, 25, 0),
                    freshness_status=FreshnessStatus.fresh,
                ),
            )
        ],
        total_items=1,
        page=PageInfo(limit=limit, next_cursor=None, has_more=False),
    )


@app.post(
    "/api/v1/watchlist/items",
    response_model=WatchlistItemResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        **AUTH_ERROR_RESPONSES,
        404: {"model": ErrorResponse, "description": "Simbolul nu există"},
        409: {"model": ErrorResponse, "description": "Acțiunea există deja în Watchlist"},
    },
    tags=["Watchlist"],
    summary="Adaugă o acțiune în Watchlist-ul privat al utilizatorului autentificat",
)
async def add_watchlist_item(
    body: AddWatchlistItemRequest,
    user_id: str = Depends(get_current_user_id),
) -> WatchlistItemResponse:
    """STUB: adaugă simbolul în Watchlist-ul utilizatorului autentificat (`user_id`)."""
    _ = user_id
    return WatchlistItemResponse(
        symbol=body.symbol,
        company_name="Apple Inc.",
        added_at=datetime(2026, 4, 14, 14, 27, 12),
        price_summary=PriceSummary(
            price=Decimal("227.45"),
            previous_close=Decimal("223.10"),
            price_change=Decimal("4.35"),
            price_change_percent=Decimal("1.95"),
            currency="USD",
            source_timestamp=datetime(2026, 4, 14, 14, 25, 0),
            freshness_status=FreshnessStatus.fresh,
        ),
    )


@app.delete(
    "/api/v1/watchlist/items/{symbol}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        **AUTH_ERROR_RESPONSES,
        404: {"model": ErrorResponse, "description": "Acțiunea nu se află în Watchlist"},
    },
    tags=["Watchlist"],
    summary="Elimină o acțiune din Watchlist-ul privat al utilizatorului autentificat",
)
async def remove_watchlist_item(
    symbol: str = Path(..., min_length=1, max_length=12, pattern=r"^[A-Z0-9.\-]+$", examples=["AAPL"]),
    user_id: str = Depends(get_current_user_id),
) -> Response:
    """STUB: elimină simbolul din Watchlist-ul utilizatorului autentificat (`user_id`)."""
    _ = (symbol, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
