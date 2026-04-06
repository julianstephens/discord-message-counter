terraform {
  backend "gcs" {
    bucket = "cyborg_dev_tf_state"
    prefix   = "discord_msg_ctr"
  }
  required_version = ">= 1.14"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "= 7.26.0"
    }
  }
}

module "discord_msg_ctr" {
  source = "../.."
  project_id = "wsl-ubuntu-ws"
  bucket_name = "discord-msg-ctr-dev"
  region = "us-east1"
}
