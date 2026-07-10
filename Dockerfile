FROM public.ecr.aws/lambda/python:3.13

# Install dependencies before copying app code — maximizes layer cache reuse.
# Rebuild only triggers when requirements-prod.txt changes.
COPY requirements-prod.txt ${LAMBDA_TASK_ROOT}/
RUN pip install --no-cache-dir -r requirements-prod.txt

# Application code
COPY app/ ${LAMBDA_TASK_ROOT}/app/

# Lambda entry point
COPY lambda_handler.py ${LAMBDA_TASK_ROOT}/

CMD ["lambda_handler.handler"]
