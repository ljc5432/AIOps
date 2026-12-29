"""Threads worker for native verification; production Linux uses prefork instead."""
from .bench_app import celery_app

if __name__ == "__main__":
    celery_app.worker_main(["worker", "--pool=threads", "--concurrency=2", "--loglevel=info",
                           "-Q", "control,ingestion,compute,diagnosis",
                           "--without-gossip", "--without-mingle"])
