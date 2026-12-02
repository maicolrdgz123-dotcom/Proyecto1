import os

from dotenv import load_dotenv

load_dotenv()


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "clave-local-para-desarrollo")
    JSON_AS_ASCII = False

