from django.urls import path

from . import api_v1

urlpatterns = [
    path('today/', api_v1.today_view, name='api_v1_today'),
    path('habitos/', api_v1.habitos_collection_view, name='api_v1_habitos'),
    path('habitos/reorder/', api_v1.habitos_reorder_view, name='api_v1_habitos_reorder'),
    path('habitos/<int:habito_id>/', api_v1.habito_detail_view, name='api_v1_habito_detail'),
    path('habitos/<int:habito_id>/archive/', api_v1.habito_archive_view, name='api_v1_habito_archive'),
    path('habitos/<int:habito_id>/complete/', api_v1.habito_complete_view, name='api_v1_habito_complete'),
    path('habitos/<int:habito_id>/historial/', api_v1.habito_historial_view, name='api_v1_habito_historial'),
    path(
        'habitos/<int:habito_id>/historial/duration/',
        api_v1.habito_historial_duration_view,
        name='api_v1_habito_historial_duration',
    ),
    path('historial/', api_v1.global_historial_view, name='api_v1_global_historial'),
    path('historial/<int:historial_id>/', api_v1.historial_detail_view, name='api_v1_historial_detail'),
    path('subtareas/<int:subtarea_id>/toggle/', api_v1.subtarea_toggle_view, name='api_v1_subtarea_toggle'),
    path('tags/', api_v1.tags_collection_view, name='api_v1_tags'),
    path('tags/<int:tag_id>/', api_v1.tag_detail_view, name='api_v1_tag_detail'),
    path('baules/', api_v1.baules_collection_view, name='api_v1_baules'),
    path('baules/<int:baul_id>/', api_v1.baul_detail_view, name='api_v1_baul_detail'),
    path('tipos/', api_v1.tipos_list_view, name='api_v1_tipos'),
    path('stats/', api_v1.stats_view, name='api_v1_stats'),
    path('user/config/', api_v1.user_config_view, name='api_v1_user_config'),
    path('openapi.json', api_v1.openapi_schema_view, name='api_v1_openapi'),
]
