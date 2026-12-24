from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from apps.accounts.models import ApprovalRequest, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ('name', 'email', 'user_type', 'is_approved', 'is_active', 'created_at')
    list_filter = ('user_type', 'is_approved', 'is_active', 'is_admin')
    search_fields = ('name', 'email', 'cpf', 'cnpj')
    ordering = ('-created_at',)
    filter_horizontal = ()
    fieldsets = (
        (None, {'fields': ('name', 'email', 'password')}),
        ('Tipo', {'fields': ('user_type', 'cpf', 'cnpj', 'orgao_nome', 'telefone')}),
        ('Município', {'fields': ('municipio_ibge_id', 'municipio_nome', 'municipio_uf', 'municipio_origem_id', 'municipio_origem_nome', 'municipio_origem_uf')}),
        ('Status', {'fields': ('is_active', 'is_admin', 'is_approved', 'approved_by', 'approved_at')}),
    )
    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('name', 'email', 'user_type', 'password1', 'password2'),
        }),
    )

    def lookup_allowed(self, lookup, value, request=None):
        # ``?reports_created__id__exact=`` revelaria o autor de um chamado anônimo
        if lookup.startswith(('reports_created', 'actions_made')) and not request.user.is_platform_owner:
            return False
        return super().lookup_allowed(lookup, value, request)

    def has_delete_permission(self, request, obj=None):
        # A confirmação de exclusão lista o histórico do usuário e revelaria
        # chamados anônimos; os demais administradores podem desativar a conta.
        return request.user.is_platform_owner


@admin.register(ApprovalRequest)
class ApprovalRequestAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'agency', 'status', 'requested_at')
    list_filter = ('status',)
    ordering = ('-requested_at',)
