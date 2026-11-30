"""
Cloud storage for test case files.

The migration code (PolygonAPI.migrate_to_storage) only talks to StorageBackend.
Which provider is used is decided in get_storage() from STORAGE_PROVIDER, so
switching provider is a .env change and adding one is a new subclass here.

File layout (same for every provider):
    test_cases/{problem_id}/{NN}      input of test NN  (01, 02, ...)
    test_cases/{problem_id}/{NN}.a    expected output of test NN
    test_cases/{problem_id}/custom_checker[.cpp]   only for custom checkers
"""
import logging
import os
from abc import ABC, abstractmethod

from django.conf import settings

logger = logging.getLogger(__name__)


class StorageConfigError(Exception):
    """Raised when the storage settings in .env are missing or wrong."""


class StorageBackend(ABC):
    """What the migration flow needs from a storage provider."""

    name = "storage"

    @abstractmethod
    def put_object(self, key, data):
        """Write bytes to `key`, replacing anything already there."""

    @abstractmethod
    def delete_prefix(self, prefix):
        """Delete every object whose key starts with `prefix`. Returns how many were deleted."""

    # The key layout lives here once, so providers cannot drift apart.

    def problem_prefix(self, problem_id):
        return f"test_cases/{problem_id}/"

    def upload_test_case(self, problem_id, number, input_text, output_text):
        base = f"{self.problem_prefix(problem_id)}{number:02d}"
        self.put_object(base, input_text.encode("utf-8"))
        self.put_object(base + ".a", output_text.encode("utf-8"))

    def upload_checker(self, problem_id, filename, data):
        self.put_object(self.problem_prefix(problem_id) + filename, data)

    def empty_problem(self, problem_id):
        return self.delete_prefix(self.problem_prefix(problem_id))


class S3Storage(StorageBackend):
    """AWS S3. Also works with S3-compatible services (MinIO, Cloudflare R2) when endpoint_url is set."""

    name = "S3"

    def __init__(self, bucket, access_key, secret_key, region, endpoint_url=None):
        import boto3

        self.bucket = bucket
        self.client = boto3.client(
            "s3",
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name=region,
            endpoint_url=endpoint_url or None,
        )

    def put_object(self, key, data):
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data)
        logger.info("Uploaded %s (%d bytes) to bucket %s", key, len(data), self.bucket)

    def delete_prefix(self, prefix):
        deleted = 0
        pages = self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix)
        for page in pages:
            objects = [{"Key": o["Key"]} for o in page.get("Contents", [])]
            if objects:
                self.client.delete_objects(Bucket=self.bucket, Delete={"Objects": objects})
                deleted += len(objects)
        logger.info("Deleted %d object(s) under %s in bucket %s", deleted, prefix, self.bucket)
        return deleted


class AzureStorage(StorageBackend):
    """Azure Blob Storage, same login method the starter code used (username + password)."""

    name = "Azure"

    def __init__(self, account_url, tenant_id, client_id, username, password, container):
        from azure.identity import UsernamePasswordCredential
        from azure.storage.blob import BlobServiceClient

        credential = UsernamePasswordCredential(
            tenant_id=tenant_id, client_id=client_id, username=username, password=password)
        service = BlobServiceClient(account_url=account_url, credential=credential)
        self.container = service.get_container_client(container)

    def put_object(self, key, data):
        self.container.upload_blob(key, data, overwrite=True)
        logger.info("Uploaded blob %s (%d bytes)", key, len(data))

    def delete_prefix(self, prefix):
        names = [blob.name for blob in self.container.list_blobs(name_starts_with=prefix)]
        for name in names:
            self.container.delete_blob(name)
        logger.info("Deleted %d blob(s) under %s", len(names), prefix)
        return len(names)


def _env(*names):
    """Read required environment variables, and name all the missing ones in one error."""
    missing = [n for n in names if not os.getenv(n)]
    if missing:
        raise StorageConfigError("Missing environment variables: " + ", ".join(missing))
    return [os.environ[n] for n in names]


def _make_s3():
    key, secret, bucket, region = _env(
        "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_STORAGE_BUCKET_NAME", "AWS_S3_REGION_NAME")
    # Only needed for MinIO / R2. Leave it empty for real AWS.
    endpoint_url = os.getenv("AWS_S3_ENDPOINT_URL")
    return S3Storage(bucket, key, secret, region, endpoint_url)


def _make_azure():
    return AzureStorage(*_env(
        "AZURE_STORAGE_ACCOUNT_URL", "AZURE_TENANT_ID", "AZURE_CLIENT_ID",
        "AZURE_USERNAME", "AZURE_PASSWORD", "AZURE_CONTAINER_NAME"))


# STORAGE_PROVIDER value -> function that builds the backend.
# minio and r2 speak the S3 API, so they reuse S3Storage with AWS_S3_ENDPOINT_URL.
PROVIDERS = {
    "s3": _make_s3,
    "minio": _make_s3,
    "r2": _make_s3,
    "azure": _make_azure,
}


def get_storage():
    """Return the storage backend selected by STORAGE_PROVIDER."""
    provider = (settings.STORAGE_PROVIDER or "").strip().lower()
    if provider not in PROVIDERS:
        raise StorageConfigError(
            f"Unknown STORAGE_PROVIDER '{provider}'. Use one of: {', '.join(sorted(PROVIDERS))}")
    return PROVIDERS[provider]()
