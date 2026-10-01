from rest_framework.response import Response


def validation_response(serializer):
    if serializer.is_valid():
        return None
    messages = []
    for field, errors in serializer.errors.items():
        detail = '; '.join(str(error) for error in errors) if isinstance(errors, list) else str(errors)
        messages.append(f'{field.replace("_", " ")}: {detail}')
    return Response({'error': '. '.join(messages)}, status=400)
