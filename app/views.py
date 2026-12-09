from django.http import HttpResponse
from django.shortcuts import render


def homepage(request):
    return render(request, "public/index.html")


def healthz(request):
    return HttpResponse("ok", content_type="text/plain")
