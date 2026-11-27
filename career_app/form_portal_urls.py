from django.urls import path

from . import form_portal as fp

urlpatterns = [
    path('login/google/', fp.login_google),
    path('login/admin/', fp.login_admin),
    path('me/', fp.me),
    path('forms/', fp.my_forms),
    path('forms/<int:pk>/', fp.my_form),
    path('forms/<int:pk>/shares/', fp.my_form_shares),
    path('forms/<int:pk>/responses/', fp.my_form_responses),
    path('forms/<int:pk>/summary/', fp.my_form_summary),
]
