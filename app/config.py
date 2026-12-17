import os
from functools import lru_cache

class Settings:
    def __init__(self):
        self.database_url = os.getenv("DATABASE_URL", "sqlite:///./data/orders.db")
        self.redis_url = os.getenv("REDIS_URL", "")
        self.rabbitmq_url = os.getenv("RABBITMQ_URL", "")
        self.outbox_poll_seconds = float(os.getenv("OUTBOX_POLL_SECONDS", "2"))

@lru_cache
def get_settings():
    return Settings()
