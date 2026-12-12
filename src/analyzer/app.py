import json


def handler(event, context):
    # Skeleton: the Bedrock analyzer replaces this on Saturday.
    return {
        "statusCode": 501,
        "headers": {"content-type": "application/json"},
        "body": json.dumps({"error": "analyzer not built yet"}),
    }
