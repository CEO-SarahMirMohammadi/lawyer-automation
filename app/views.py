from django.conf import settings
from django.http import HttpResponse


def homepage(request):
    homepage_path = (
        settings.BASE_DIR / "app" / "templates" / "public" / "index.html"
    )
    return HttpResponse(homepage_path.read_bytes(), content_type="text/html")


def healthz(request):
    return HttpResponse("ok", content_type="text/plain")
