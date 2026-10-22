from django.contrib import admin

from .models import BulkSyncItem, BulkSyncJob, PinCodeUsado, SyncJob, Televisor


@admin.register(Televisor)
class TelevisorAdmin(admin.ModelAdmin):
    list_display = (
        'mac_address', 'serial_number', 'empresa', 'numero_credito',
        'inhabilitado', 'created_at',
    )
    list_filter = ('empresa', 'inhabilitado')
    search_fields = ('mac_address', 'serial_number', 'numero_credito')
    list_select_related = ('empresa',)


class BitacoraAdminMixin:
    """Las tablas que dejan constancia (quién, cuándo, desde qué IP) no se
    crean ni se borran a mano: un historial que se puede retocar desde el admin
    no prueba nada.

    Los jobs conservan editable su estado de ejecución (estado, error…) para
    poder destrabar uno que se quedó colgado; lo que identifica la acción —
    autor, IP, empresa, televisor, fecha— queda fijo.
    """

    def has_add_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(SyncJob)
class SyncJobAdmin(BitacoraAdminMixin, admin.ModelAdmin):
    list_display = (
        'id', 'televisor', 'empresa', 'inhabilitar', 'estado', 'porcentaje', 'creado',
    )
    list_filter = ('empresa', 'estado', 'inhabilitar')
    readonly_fields = (
        'empresa', 'televisor', 'inhabilitar', 'usuario', 'ip',
        'creado', 'actualizado', 'terminado_en',
    )
    list_select_related = ('empresa', 'televisor')


@admin.register(PinCodeUsado)
class PinCodeUsadoAdmin(BitacoraAdminMixin, admin.ModelAdmin):
    list_display = ('mac_address', 'empresa', 'passcode', 'pin_code', 'creado')
    list_filter = ('empresa',)
    search_fields = ('mac_address', 'passcode', 'pin_code')
    list_select_related = ('empresa',)

    # Un pin entregado no tiene estado que destrabar: entero de solo lectura.
    def has_change_permission(self, request, obj=None):
        return False


class BulkSyncItemInline(BitacoraAdminMixin, admin.TabularInline):
    model = BulkSyncItem
    extra = 0
    readonly_fields = ('televisor', 'mac_address', 'inhabilitar')


@admin.register(BulkSyncJob)
class BulkSyncJobAdmin(BitacoraAdminMixin, admin.ModelAdmin):
    list_display = (
        'id', 'empresa', 'estado', 'procesados', 'total', 'ok_count',
        'error_count', 'creado',
    )
    list_filter = ('empresa', 'estado')
    readonly_fields = (
        'empresa', 'modo', 'usuario', 'ip', 'creado', 'actualizado', 'terminado_en',
    )
    inlines = [BulkSyncItemInline]
