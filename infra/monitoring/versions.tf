terraform {
  required_version = ">= 1.9"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 6.0, < 8.0"
    }
  }

  # Same bucket as infra/platform, different prefix. See `make monitoring`.
  backend "gcs" {}
}

provider "google" {
  project = var.project_id
}
