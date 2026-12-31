from setuptools import setup, find_packages

setup(
    name="api_interface",
    version="1.0",
    license="AGPL-3.0-or-later",
    author="Andrii Bohomolov",
    packages=find_packages(),
    install_requires=["pydantic>=2.0", "common==1.0+mrgr"],
)
