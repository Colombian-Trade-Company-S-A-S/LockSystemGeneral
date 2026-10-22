from django.contrib import admin

from .models import Evento


@admin.register(Evento)
class EventoAdmin(admin.ModelAdmin):
    # Solo lectura de punta a punta: la bitácora no se crea, edita ni borra a
    # mano. Un historial que se puede retocar desde el admin no prueba nada.
    list_display = (
        'momento', 'categoria', 'accion', 'resultado', 'empresa_nombre',
        'actor', 'ip', 'objeto_etiqueta',
    )
    list_filter = ('categoria', 'resultado', 'empresa')
    search_fields = ('actor', 'objeto_etiqueta', 'objeto_id', 'ip', 'accion')
    date_hierarchy = 'momento'
    list_select_related = ('empresa',)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
