"""Tạo SparkSession dùng chung (local mode) với múi giờ VN và ghi đè partition động."""
import os
from pyspark.sql import SparkSession
from processing.config import TIMEZONE

def get_spark(app: str = "traffic-processing") -> SparkSession:
    return (
        SparkSession.builder.appName(app)
        .master(os.environ.get("SPARK_MASTER", "local[*]"))
        .config("spark.driver.memory", os.environ.get("SPARK_DRIVER_MEMORY", "6g"))
        .config("spark.driver.extraJavaOptions", "-Xss64m")
        .config("spark.sql.session.timeZone", TIMEZONE)
        .config("spark.sql.sources.partitionOverwriteMode", "dynamic")
        # giữ cột partition (date=2026-11-04) là chuỗi, không tự đổi thành kiểu ngày
        .config("spark.sql.sources.partitionColumnTypeInference.enabled", "false")
        .config("spark.sql.shuffle.partitions", os.environ.get("SPARK_SHUFFLE_PARTITIONS", "16"))
        # local mode: broadcast join không lợi gì mà làm tràn RAM driver ở build_features (9 phép nối song song)
        .config("spark.sql.autoBroadcastJoinThreshold", "-1")
        .config("spark.sql.parquet.compression.codec", "zstd")
        .config("spark.ui.showConsoleProgress", "false")
        .getOrCreate()
    )