# Read by gunicorn from the working directory (/app). Only the port lives
# here, so one image serves both hosts: lithium's tunnel routes to
# arxiver:8000 (the default); oracle's compose sets PORT=5000 to keep its
# 7854:5000 mapping. Everything else is on the Dockerfile's command line.
import os

bind = '0.0.0.0:' + os.environ.get('PORT', '8000')
