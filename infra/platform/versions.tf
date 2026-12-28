terraform {
  required_version = ">= 1.9"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 6.0, < 8.0"
    }
  }

  # State lives in a versioned bucket that `make state` creates. The bucket
  # name depends on the project, so `make platform` passes it at init time.
  backend "gcs" {}
}

provider "google" {
  project = var.project_id
  region  = var.region

  default_labels = {
    project    = "sre-reference-app-gke"
    managed_by = "terraform"
  }
}
