# generative-geojson

> **Natural language → full analytical DuckDB SQL → GeoJSON.** Ask questions about world countries in plain Japanese or English; the server generates a complete SQL query (WITH CTEs, JOINs, ORDER BY, computed columns), executes it against World Bank WDI data joined with Natural Earth geometry, and returns a GeoJSON FeatureCollection ready for MapLibre.

| | |
| --- | --- |
| **viewer** | https://yuiseki.github.io/generative-geojson/ |
| **API** | https://generative-geojson.yuiseki.com/analyze?q=人口密度が一番高い国は？ |
| **data source** | [wdi-to-parquet](https://github.com/yuiseki/wdi-to-parquet) — World Bank WDI as Parquet |

## What it does

```
User question
  "人口密度が一番高い国は？"
       ↓
  LLM (OpenAI-compatible)
  generates a full SELECT SQL
  — WITH CTEs, JOIN, ORDER BY, computed columns —
       ↓
  DuckDB reads two Parquet files over HTTPS:
    wdi_basic_annual.parquet   (WDI indicators, 16 types, 1990-2024)
    ne_50m_admin_0_countries   (Natural Earth 50m country polygons)
       ↓
  GeoJSON FeatureCollection
  { "features": [{ "geometry": {...}, "properties": { "name_ja": "シンガポール", "value": 8292 }}] }
       ↓
  MapLibre GL JS renders the result on a world map
```

## Why this exists — sibling project comparison

This project is a deliberate counterpart to [generative-vector-tile](https://github.com/yuiseki/generative-vector-tile):

| | [generative-vector-tile](https://github.com/yuiseki/generative-vector-tile) | **generative-geojson** |
|---|---|---|
| **LLM output** | WHERE clause only | Full SELECT (JOIN, ORDER BY, CTE, computed cols) |
| **Response** | MVT tiles (z/x/y) | GeoJSON FeatureCollection |
| **Use case** | "Show all buildings > 100m tall near me" | "Which country has the highest population density?" |
| **Data** | Overture Maps, Natural Earth | World Bank WDI + Natural Earth |
| **Query cost** | Per tile (bbox-scoped) | Per question (global scan, small data) |

The WHERE-clause restriction in `generative-vector-tile` was intentional — it keeps the LLM focused and prevents runaway queries against large S3 GeoParquet files. Here, the WDI data is small enough (655 KB) that full analytical SQL is safe and necessary.

## Relationship with wdi-to-parquet

[wdi-to-parquet](https://github.com/yuiseki/wdi-to-parquet) is the data pipeline that produces the Parquet file this service reads. It downloads World Bank WDI CSV exports, filters to real countries (excluding aggregate regions like "World"), melts the wide format to long, and writes a compressed Parquet file.

```
wdi-to-parquet (pipeline)
  → fetches WDI CSV from api.worldbank.org (cached 30 days)
  → writes wdi_basic_annual.parquet (655 KB, ZSTD)
  → hosted at z.yuiseki.net/static/worldbank/

generative-geojson (service)
  → reads wdi_basic_annual.parquet via DuckDB httpfs
  → joins with Natural Earth 50m geometry
  → serves /analyze?q= endpoint
```

The two repositories are intentionally separate: the data pipeline is a standalone CLI tool that can be run independently to refresh the Parquet, while the service just reads a stable HTTPS URL with no build-time data dependency.

## Data

### WDI indicators (16 total, 1990–2024 annual)

| Code | Description |
|------|-------------|
| SP.POP.TOTL | Population, total |
| SP.POP.GROW | Population growth (annual %) |
| NY.GDP.MKTP.CD | GDP (current US$) |
| NY.GDP.PCAP.CD | GDP per capita (current US$) |
| AG.SRF.TOTL.K2 | Surface area (sq. km) |
| SP.URB.TOTL.IN.ZS | Urban population (% of total) |
| SP.DYN.LE00.IN | Life expectancy at birth |
| SP.DYN.TFRT.IN | Fertility rate (births per woman) |
| SH.DYN.MORT | Mortality rate, under-5 |
| SE.ADT.LITR.ZS | Literacy rate, adult total |
| NY.GNP.PCAP.CD | GNI per capita (Atlas method) |
| SI.POV.GINI | Gini index |
| SL.UEM.TOTL.ZS | Unemployment, total (%) |
| EN.ATM.CO2E.PC | CO2 emissions (metric tons per capita) |
| AG.LND.FRST.ZS | Forest area (% of land area) |
| IT.NET.USER.ZS | Individuals using the Internet (%) |

### Geometry

Natural Earth 50m Admin-0 country polygons, hosted at `z.yuiseki.net/static/natural-earth/`. JOIN key: `wdi.iso3 = adm0.iso_a3`.

## API

```
GET /analyze?q=<question>&limit=<int>

Response: GeoJSON FeatureCollection
  features[].geometry      — country polygon (from Natural Earth)
  features[].properties    — name_ja, name, value, and any other computed columns
  _sql                     — the generated SQL (for transparency / debugging)
```

```bash
curl "https://generative-geojson.yuiseki.com/analyze?q=人口密度が一番高い国は？"
curl "https://generative-geojson.yuiseki.com/analyze?q=平均寿命が長い上位10ヶ国&limit=10"
curl "https://generative-geojson.yuiseki.com/analyze?q=CO2 emissions per capita top 10"
```

## Run locally

```bash
cp .env.example .env
# edit .env: set OPENAI_API_KEY or OPENAI_BASE_URL for a local llama-server

uv sync
uv run python -m generative_geojson.server
# → http://127.0.0.1:8081/analyze?q=...

# Viewer (in another terminal):
python -m http.server --directory docs 8090
# → http://localhost:8090/?server=http://127.0.0.1:8081
```

## LLM backend

Any OpenAI-compatible chat completions endpoint with `response_format` (JSON Schema) support.

```env
# OpenAI cloud
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-5.1

# Local llama-server (e.g. Qwen3-35B-A3B)
OPENAI_BASE_URL=http://127.0.0.1:8080/v1
OPENAI_API_KEY=dummy
OPENAI_MODEL=your-model-alias
LLM_TIMEOUT_S=60
```

## Viewer

The static viewer at `docs/index.html` is served via GitHub Pages. It supports:

- Natural language input with Enter key
- 8 example questions as clickable chips
- Auto-fit map bounds to query results
- Country name labels (`name_ja` preferred)
- Click popup showing all feature properties
- Collapsible generated SQL panel
- `?q=` URL parameter for shareable links
- `?server=` parameter to point at a local backend

## Deploy (Knative)

```bash
docker build -t generative-geojson:0.1.0 -f docker/Dockerfile .
docker save generative-geojson:0.1.0 | ctr -n=k8s.io images import -
kubectl apply -f k8s/ksvc.yaml
```

## Tests

```bash
uv run pytest          # 37 unit tests, no network required
uv run ruff check src/ tests/
```

## Architecture

```
src/generative_geojson/
  catalog.py   — table registry (wdi + adm0 URLs, column schemas, LLM system prompt)
  llm.py       — OpenAI client pool, SqlTranslation structured output, validate_sql()
  query.py     — DuckDB execution, find_geometry_column, rows_to_geojson
  server.py    — FastAPI: GET /health, GET /datasets, GET /analyze
```

## License

MIT. World Bank WDI data is open under [CC BY 4.0](https://datacatalog.worldbank.org/public-licenses). Natural Earth data is public domain.
