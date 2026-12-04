from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm
from django.utils.translation import gettext_lazy as _

from django.core.files.uploadedfile import UploadedFile

from .images import sanitize_report_photo
from .models import Report

User = get_user_model()


class SignUpForm(UserCreationForm):
    full_name = forms.CharField(max_length=300)
    email = forms.EmailField()

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")

    def clean_full_name(self):
        parts = self.cleaned_data["full_name"].strip().split(None, 1)
        if not parts or len(parts[0]) > 150 or (len(parts) > 1 and len(parts[1]) > 150):
            raise forms.ValidationError(_("Името е предолго."))
        return " ".join(parts)

    def clean_email(self):
        email = self.cleaned_data["email"].strip()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(_("Овој е-маил веќе е регистриран."))
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        parts = self.cleaned_data["full_name"].split(None, 1)
        user.first_name = parts[0]
        user.last_name = parts[1] if len(parts) > 1 else ""
        user.email = self.cleaned_data["email"]
        if commit:
            user.save()
        return user


class ProfileForm(forms.Form):
    full_name = forms.CharField(max_length=300)
    email = forms.EmailField()
    photo = forms.ImageField(required=False)
    remove_photo = forms.BooleanField(required=False)

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_full_name(self):
        parts = self.cleaned_data["full_name"].strip().split(None, 1)
        if not parts or len(parts[0]) > 150 or (len(parts) > 1 and len(parts[1]) > 150):
            raise forms.ValidationError(_("Името е предолго."))
        return " ".join(parts)

    def clean_email(self):
        email = self.cleaned_data["email"].strip()
        if User.objects.filter(email__iexact=email).exclude(pk=self.user.pk).exists():
            raise forms.ValidationError(_("Овој е-маил веќе е регистриран."))
        return email

    def clean_photo(self):
        f = self.cleaned_data.get("photo")
        if f:
            if f.size > 3 * 1024 * 1024:
                raise forms.ValidationError(_("Сликата е премногу голема (најмногу 3 MB)."))
            fmt = getattr(getattr(f, "image", None), "format", None)
            if fmt not in ("JPEG", "PNG", "WEBP"):
                raise forms.ValidationError(_("Дозволени се JPG, PNG или WEBP."))
        return f


class ReportForm(forms.ModelForm):
    class Meta:
        model = Report
        fields = ["title", "place", "description", "lat", "lon", "photo"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("lat", "lon"):
            self.fields[name].error_messages["required"] = _("Избери локација на мапата или внеси адреса.")
            self.fields[name].error_messages["invalid"] = _("Избери локација на мапата или внеси адреса.")

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        # Само НОВО прикачена слика се обработува (проверка + ротација + смалување + бришење на EXIF/GPS).
        # При измена, веќе зачуваната слика (FieldFile) или „тргни ја сликата“ (False) се пропуштаат како што се.
        return sanitize_report_photo(photo) if isinstance(photo, UploadedFile) else photo

    def clean(self):
        data = super().clean()
        lat, lon = data.get("lat"), data.get("lon")
        if lat is not None and lon is not None and not (40.8 <= lat <= 42.4 and 20.4 <= lon <= 23.1):
            raise forms.ValidationError(_("Локацијата мора да е во Македонија."))
        return data