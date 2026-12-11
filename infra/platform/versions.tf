terraform {
  required_version = ">= 1.9"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 6.0, < 8.0"
    }
  }

  # Local state keeps the lab to one command. For anything shared, create a
  # versioned GCS bucket and uncomment:
  # backend "gcs" {
  #   bucket = "YOUR_STATE_BUCKET"
  #   prefix = "sre-reference-gke/platform"
  # }
}

provider "google" {
  project = var.project_id
  region  = var.region

  default_labels = {
    project    = "sre-reference-gke"
    managed_by = "terraform"
  }
}
