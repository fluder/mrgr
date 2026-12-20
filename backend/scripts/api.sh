#!/bin/bash

uvicorn main:app --host 0.0.0.0 --port 80 --workers 1 --reload --root-path /api --ws-max-size=540672
