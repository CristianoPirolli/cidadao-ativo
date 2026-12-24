from django.contrib import admin

from apps.reports.models import Report, ReportHistory, ReportUrgencyVote


class ProtectAuthorMixin:
    """Só o dono da plataforma descobre o autor de um chamado anônimo."""

    def lookup_allowed(self, lookup, value, request=None):
        # Impede filtrar pela URL (``?user__id__exact=``), o que revelaria o autor
        if lookup.startswith('user') and not request.user.is_platform_owner:
            return False
        return super().lookup_allowed(lookup, value, request)


@admin.register(Report)
class ReportAdmin(ProtectAuthorMixin, admin.ModelAdmin):
    list_display = ('id', 'title', 'category', 'status', 'municipio_nome', 'created_at')
    list_filter = ('status', 'category')
    search_fields = ('title', 'description', 'municipio_nome')
    ordering = ('-created_at',)

    def get_exclude(self, request, obj=None):
        if obj and obj.is_anonymous and not request.user.is_platform_owner:
            return ('user',)
        return super().get_exclude(request, obj)

    def get_readonly_fields(self, request, obj=None):
        if request.user.is_platform_owner:
            return super().get_readonly_fields(request, obj)
        return (*super().get_readonly_fields(request, obj), 'is_anonymous')


@admin.register(ReportHistory)
class ReportHistoryAdmin(ProtectAuthorMixin, admin.ModelAdmin):
    list_display = ('id', 'report', 'actor', 'action', 'created_at')
    list_filter = ('action',)
    ordering = ('-created_at',)
    list_select_related = ('report', 'user')

    def get_list_display(self, request):
        if request.user.is_platform_owner:
            return ('id', 'report', 'user', 'action', 'created_at')
        return super().get_list_display(request)

    def get_exclude(self, request, obj=None):
        if obj and obj.is_by_anonymous_author and not request.user.is_platform_owner:
            return ('user',)
        return super().get_exclude(request, obj)

    def get_readonly_fields(self, request, obj=None):
        if obj and obj.is_by_anonymous_author and not request.user.is_platform_owner:
            return (*super().get_readonly_fields(request, obj), 'report')
        return super().get_readonly_fields(request, obj)

    @admin.display(description='usuário')
    def actor(self, entry):
        return 'Anônimo' if entry.is_by_anonymous_author else entry.user


@admin.register(ReportUrgencyVote)
class ReportUrgencyVoteAdmin(admin.ModelAdmin):
    list_display = ('id', 'report', 'user', 'created_at')
    ordering = ('-created_at',)

