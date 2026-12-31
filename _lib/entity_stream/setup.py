from setuptools import setup

with open("requirements.txt") as f:
    requirements = [line.strip() for line in f if line.strip() and not line.startswith("#")]

setup(
   name="entity-stream",
   version="1.0",
   license="AGPL-3.0-or-later",
   author="Andrii Bohomolov",
   packages=[
       "entity_stream",
       "entity_stream.schemas",
       "entity_stream.tests",
       "entity_stream.engines",
       "entity_stream.engines.bus",
       "entity_stream.engines.db",
   ],
   extras_require={
        "mongo": ["pymongo"],
        "postgres": ["psycopg2-binary"],
   },
   scripts=[
        "scripts/cdc_consumer",
   ],
   install_requires=requirements + ["common==1.0+mrgr"],
)
