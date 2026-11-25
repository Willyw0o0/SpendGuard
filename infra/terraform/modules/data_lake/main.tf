# The data lake bucket. One bucket, four prefixes:
#   raw/<table>/load_date=.../   JSON Lines written by the extract Lambda (append only)
#   curated/<table>/            Parquet written by the Glue job (rebuilt each run)
#   state/watermarks/           one small JSON file per table, the Lambda's bookmark
#   scripts/                    the Glue job's Python file

resource "aws_s3_bucket" "lake" {
  # checkov:skip=CKV_AWS_18:Access logs need a second bucket. CloudTrail data events are the planned audit trail (docs/design/028).
  # checkov:skip=CKV_AWS_144:raw/ can be rebuilt from the app database, so cross region replication is not worth the cost.
  # checkov:skip=CKV2_AWS_62:Nothing consumes S3 events. Step Functions drives the pipeline.
  bucket        = "${var.name_prefix}-lake-${var.account_id}"
  force_destroy = var.force_destroy
}

# Nothing in this bucket is ever public.
resource "aws_s3_bucket_public_access_block" "lake" {
  bucket                  = aws_s3_bucket.lake.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Only the bucket owner owns objects. This also turns off ACLs entirely.
resource "aws_s3_bucket_ownership_controls" "lake" {
  bucket = aws_s3_bucket.lake.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

# Versioning keeps the old copy when a watermark file is overwritten, so a
# bad run can be rolled back by restoring the previous watermark.
resource "aws_s3_bucket_versioning" "lake" {
  bucket = aws_s3_bucket.lake.id
  versioning_configuration {
    status = "Enabled"
  }
}

# Encrypt every object with the environment's KMS key. The bucket key cuts
# KMS calls (and cost) by caching a data key per bucket.
resource "aws_s3_bucket_server_side_encryption_configuration" "lake" {
  bucket = aws_s3_bucket.lake.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = var.kms_key_arn
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "lake" {
  bucket = aws_s3_bucket.lake.id

  rule {
    id     = "expire-raw"
    status = "Enabled"
    filter {
      prefix = "raw/"
    }
    expiration {
      days = var.raw_retention_days
    }
  }

  # Old versions only exist for rollback. A month is plenty.
  rule {
    id     = "expire-old-versions"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = 30
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }

  depends_on = [aws_s3_bucket_versioning.lake]
}

# Refuse any request that is not over HTTPS.
resource "aws_s3_bucket_policy" "lake" {
  bucket = aws_s3_bucket.lake.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.lake.arn, "${aws_s3_bucket.lake.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
  depends_on = [aws_s3_bucket_public_access_block.lake]
}
