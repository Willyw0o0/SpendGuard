output "bucket_name" {
  value = aws_s3_bucket.lake.bucket # the name from config, known before apply
}

output "bucket_arn" {
  value = aws_s3_bucket.lake.arn
}
