from django.contrib import admin
from .models import Baul, Habito, Historial_habitos, Subtarea, Tag, TagStats, TiposHabitos


class habitosAdimin(admin.ModelAdmin):
    list_display = ('nombre', 'fk_user', 'archivado', 'es_favorito')
    list_filter = ('fk_user', 'archivado', 'tags')
    filter_horizontal = ('tags',)


class TagAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'color', 'fk_user')
    list_filter = ('fk_user',)
    search_fields = ('nombre',)


class TagStatsAdmin(admin.ModelAdmin):
    list_display = ('tag', 'fecha', 'tiempo_total', 'tiempo_en_minutos')
    list_filter = ('tag', 'fecha')
    date_hierarchy = 'fecha'


admin.site.register(Habito, habitosAdimin)
admin.site.register(TiposHabitos)
admin.site.register(Historial_habitos)
admin.site.register(Tag, TagAdmin)
admin.site.register(TagStats, TagStatsAdmin)
admin.site.register(Subtarea)
admin.site.register(Baul)
