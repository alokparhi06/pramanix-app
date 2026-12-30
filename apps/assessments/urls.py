from django.urls import path

from . import views, views_bank, views_items, views_send

app_name = "assessments"

urlpatterns = [
    path("assessments/", views.assessment_list, name="list"),
    path("assessments/new/", views.assessment_create, name="create"),
    path("assessments/skills/suggest/", views.skill_suggest, name="skill_suggest"),
    path("assessments/<uuid:pk>/", views.review, name="detail"),
    path("assessments/<uuid:pk>/review/", views.review, name="review"),
    path("assessments/<uuid:pk>/generating/", views.generating, name="generating"),
    path("assessments/<uuid:pk>/generating/status/", views.generating_status, name="generating_status"),
    path("assessments/<uuid:pk>/generating/retry/", views.generate_retry, name="generate_retry"),
    path("assessments/<uuid:pk>/generating/from-bank/", views.generate_from_bank, name="generate_from_bank"),
    path("assessments/<uuid:pk>/approve/", views.approve, name="approve"),
    path("assessments/<uuid:pk>/duplicate/", views.duplicate, name="duplicate"),
    path("assessments/<uuid:pk>/proctoring/", views.proctoring_update, name="proctoring"),
    # S42 inline editing
    path("assessments/<uuid:pk>/items/<uuid:item_pk>/", views_items.item_card, name="item"),
    path("assessments/<uuid:pk>/items/<uuid:item_pk>/edit/", views_items.item_edit, name="item_edit"),
    path("assessments/<uuid:pk>/items/<uuid:item_pk>/regenerate/", views_items.item_regenerate,
         name="item_regenerate"),
    path("assessments/<uuid:pk>/items/<uuid:item_pk>/delete/", views_items.item_delete, name="item_delete"),
    path("assessments/<uuid:pk>/items/<uuid:item_pk>/move/", views_items.item_move, name="item_move"),
    path("assessments/<uuid:pk>/items/<uuid:item_pk>/replace/", views_items.bank_replace, name="item_replace"),
    path("assessments/<uuid:pk>/bank-search/", views_items.bank_search, name="bank_search"),
    path("assessments/<uuid:pk>/bank-add/", views_items.bank_add, name="bank_add"),
    # S44 coding review
    path("assessments/<uuid:pk>/items/<uuid:item_pk>/coding/", views_items.coding_review, name="coding"),
    path("assessments/<uuid:pk>/items/<uuid:item_pk>/coding/verify/", views_items.coding_verify,
         name="coding_verify"),
    path("assessments/<uuid:pk>/items/<uuid:item_pk>/coding/status/", views_items.coding_status,
         name="coding_status"),
    # S43 send + invitations
    path("assessments/<uuid:pk>/send/", views_send.send, name="send"),
    path("assessments/invitations/<uuid:inv_pk>/reissue/", views_send.reissue, name="reissue"),
    # S14 bank
    path("bank/", views_bank.bank, name="bank"),
    path("bank/<uuid:q_pk>/", views_bank.bank_preview, name="bank_preview"),
    path("bank/<uuid:q_pk>/status/", views_bank.bank_status, name="bank_status"),
]
