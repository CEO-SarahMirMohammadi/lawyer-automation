from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.accounts.selectors import get_authenticated_client_identity
from apps.clients.forms import ClientProfileForm
from apps.clients.services import get_own_profile, update_own_profile


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def profile(request):
    identity = get_authenticated_client_identity(request.user)
    if identity is None:
        raise PermissionDenied

    profile_data = get_own_profile(identity)
    if request.method == "POST":
        form = ClientProfileForm(request.POST, instance=profile_data)
        if form.is_valid():
            update_own_profile(
                identity,
                full_name=form.cleaned_data["full_name"],
                contact_email=form.cleaned_data["contact_email"],
            )
            messages.success(request, "اطلاعات پروفایل ذخیره شد.")
            return redirect("client_profile")
    else:
        form = ClientProfileForm(instance=profile_data)
    return render(request, "clients/profile.html", {"form": form})
