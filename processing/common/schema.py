"""Schema của 1 dòng parsed (*.jsonl.gz) – hợp của TomTom và HERE theo DATA_CONTRACT."""

from pyspark.sql.types import (ArrayType, BooleanType, DoubleType, LongType, MapType, StringType, StructField,
                               StructType)

PARSED_SCHEMA = StructType([
    # chung
    StructField("source", StringType()),            # tomtom | here
    StructField("tile_type", StringType()),         # relative | absolute | null (HERE)
    StructField("run_id", StringType()),
    StructField("ts_slot", StringType()),           # mốc crawl, ISO-8601 có múi giờ +07:00
    StructField("fetch_ts_utc", StringType()),
    StructField("seg_key", StringType()),
    StructField("region_id", StringType()),
    StructField("speed_kmh", DoubleType()),
    StructField("free_flow_kmh", DoubleType()),
    StructField("relative_speed", DoubleType()),
    StructField("road_closure", BooleanType()),
    StructField("length_m", DoubleType()),
    StructField("coords", ArrayType(ArrayType(DoubleType()))),
    # TomTom
    StructField("openlr", StringType()),
    StructField("road_category", StringType()),
    StructField("road_type", StringType()),
    StructField("tile", StringType()),
    StructField("extra", MapType(StringType(), StringType())),
    # HERE
    StructField("road_name", StringType()),
    StructField("olr", StringType()),
    StructField("functional_class", LongType()),
    StructField("speed_uncapped_kmh", DoubleType()),
    StructField("jam_factor", DoubleType()),
    StructField("confidence", DoubleType()),
    StructField("traversability", StringType()),
    StructField("junction_traversability", StringType()),
    StructField("n_subsegments", LongType()),
    StructField("source_updated", StringType()),
    StructField("query_id", StringType()),
    StructField("_corrupt_record", StringType()),
])