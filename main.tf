provider "google" {
  project = var.project_id
  region  = var.region
}

resource "google_storage_bucket" "this" {
  name     = var.bucket_name
  location = "US"

  lifecycle {
    prevent_destroy = true
  }
}
