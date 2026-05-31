"""Catalog of available tables for analytical queries.

Each table is described with its URL, columns, and purpose so the LLM
system prompt can reference them accurately.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    description: str


@dataclass(frozen=True)
class Table:
    name: str
    url: str
    description: str
    columns: tuple[Column, ...]
    alias: str = ""  # short SQL alias to use in queries


# WDI indicators with Japanese descriptions (for LLM context)
WDI_INDICATORS = {
    "SP.POP.TOTL":       "人口（総数）",
    "SP.POP.GROW":       "人口増加率（年率%）",
    "NY.GDP.MKTP.CD":    "GDP（現在価格 USD）",
    "NY.GDP.PCAP.CD":    "一人当たり GDP（現在価格 USD）",
    "AG.SRF.TOTL.K2":    "国土面積（km²）",
    "SP.URB.TOTL.IN.ZS": "都市人口比率（%）",
    "SP.DYN.LE00.IN":    "平均寿命（年）",
    "SP.DYN.TFRT.IN":    "合計特殊出生率（人/女性）",
    "SH.DYN.MORT":       "5歳未満死亡率（出生1000人当たり）",
    "SE.ADT.LITR.ZS":    "識字率 成人（%）",
    "NY.GNP.PCAP.CD":    "一人当たり GNI（USD）",
    "SI.POV.GINI":       "ジニ係数（所得不平等）",
    "SL.UEM.TOTL.ZS":    "失業率（%）",
    "EN.ATM.CO2E.PC":    "CO2 排出量（一人当たり トン）",
    "AG.LND.FRST.ZS":    "森林面積比率（%）",
    "IT.NET.USER.ZS":    "インターネット利用者率（%）",
}

TABLES: dict[str, Table] = {
    "wdi": Table(
        name="wdi",
        alias="w",
        url="https://z.yuiseki.net/static/worldbank/wdi_basic_annual.parquet",
        description="World Bank WDI indicators. Long format: one row per (country, year, indicator).",
        columns=(
            Column("iso3",      "VARCHAR", "ISO 3166-1 alpha-3 country code"),
            Column("year",      "INTEGER", "Calendar year (1990-2024)"),
            Column("indicator", "VARCHAR", f"WDI indicator code. Available: {', '.join(WDI_INDICATORS)}"),
            Column("value",     "DOUBLE",  "Indicator value"),
        ),
    ),
    "adm0": Table(
        name="adm0",
        alias="a",
        url="https://z.yuiseki.net/static/natural-earth/ne_50m_admin_0_countries.parquet",
        description="Natural Earth 50m country boundaries with names and geometry.",
        columns=(
            Column("iso_a3",   "VARCHAR",  "ISO3 code (JOIN key to wdi.iso3)"),
            Column("name",     "VARCHAR",  "Country name in English"),
            Column("name_ja",  "VARCHAR",  "Country name in Japanese"),
            Column("geometry", "GEOMETRY", "Country polygon (EPSG:4326)"),
            Column("continent","VARCHAR",  "Continent name"),
            Column("region_wb","VARCHAR",  "World Bank region"),
        ),
    ),
}


def get_table(name: str) -> Table:
    return TABLES[name]


def build_system_prompt() -> str:
    indicator_lines = "\n".join(
        f"  {code}: {label}" for code, label in WDI_INDICATORS.items()
    )
    wdi_url = TABLES["wdi"].url
    adm0_url = TABLES["adm0"].url

    return f"""You generate a DuckDB SQL SELECT statement that answers a natural-language question about world countries using World Bank WDI data joined with geographic boundaries.

## Available tables

### wdi  (read from '{wdi_url}')
Long-format time series. Columns: iso3 VARCHAR, year INTEGER, indicator VARCHAR, value DOUBLE.
Available indicator codes:
{indicator_lines}

### adm0  (read from '{adm0_url}')
Natural Earth 50m country polygons. Columns: iso_a3 VARCHAR, name VARCHAR, name_ja VARCHAR, geometry GEOMETRY, continent VARCHAR, region_wb VARCHAR.
JOIN key: wdi.iso3 = adm0.iso_a3

## Rules

1. Output ONLY a valid DuckDB SELECT statement. No INSERT, UPDATE, DELETE, DROP, COPY, INSTALL, or LOAD.
2. The result MUST include ST_AsGeoJSON(geometry) AS geometry so the caller can build a GeoJSON FeatureCollection.
3. Always include name_ja (or name) as a column so features have a readable label.
4. Use CTEs (WITH ...) for multi-step queries (e.g. comparing two years).
5. Use the latest available year for each indicator unless the question asks for a specific year or trend.
   Latest years: population/growth → 2024, GDP → 2024, area → 2023, most others → 2023 or 2022.
6. When computing density or ratios, JOIN wdi twice (once per indicator) using different year CTEs if needed.
7. LIMIT results to a reasonable number (default 20, or 1 for "一番〜" / "most X" questions).
8. Prefer name_ja for display; fall back to name if name_ja is NULL.

## Example

Question: 人口密度が一番高い国は？
SQL:
WITH pop  AS (SELECT iso3, value AS population FROM read_parquet('{wdi_url}') WHERE indicator='SP.POP.TOTL' AND year=2024),
     area AS (SELECT iso3, value AS area_km2   FROM read_parquet('{wdi_url}') WHERE indicator='AG.SRF.TOTL.K2' AND year=2023)
SELECT
  COALESCE(a.name_ja, a.name) AS name_ja,
  ROUND(pop.population / area.area_km2) AS value,
  ST_AsGeoJSON(a.geometry) AS geometry
FROM pop
JOIN area USING (iso3)
JOIN read_parquet('{adm0_url}') AS a ON a.iso_a3 = pop.iso3
WHERE area.area_km2 > 100
ORDER BY value DESC
LIMIT 1
"""
