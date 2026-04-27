# ecoles/mixins.py
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect

class EcoleRequiredMixin(LoginRequiredMixin):
    """Mixin pour vérifier qu'une école est sélectionnée"""
    
    def dispatch(self, request, *args, **kwargs):
        if not hasattr(request, 'ecole') or not request.ecole:
            return redirect('selectionner_ecole')
        return super().dispatch(request, *args, **kwargs)
    
    def get_queryset(self):
        """Filtre automatiquement par école"""
        queryset = super().get_queryset()
        return queryset.filter(ecole=self.request.ecole)
    
    def get_context_data(self, **kwargs):
        """Ajoute l'école au contexte"""
        context = super().get_context_data(**kwargs)
        context['ecole'] = self.request.ecole
        context['profile'] = self.request.profile
        return context


class PermissionMixin(UserPassesTestMixin):
    """Mixin pour vérifier les permissions spécifiques"""
    
    permission_required = None
    
   def test_func(self):
    profile = self.request.profile
    membership = getattr(self.request, "membership", None)

    if profile.est_super_admin or self.request.user.is_superuser:
        return True

    if not membership:
        return False

    if self.permission_required == 'gerer_ecole':
        return membership.peut_gerer_ecole
    elif self.permission_required == 'gerer_finances':
        return membership.peut_gerer_finances
    elif self.permission_required == 'gerer_eleves':
        return membership.peut_gerer_eleves

    return False



class GestionEcoleMixin(EcoleRequiredMixin, PermissionMixin):
    """Pour gérer l'école complètement"""
    permission_required = 'gerer_ecole'


class GestionFinancesMixin(EcoleRequiredMixin, PermissionMixin):
    """Pour gérer les finances"""
    permission_required = 'gerer_finances'


class GestionElevesMixin(EcoleRequiredMixin, PermissionMixin):
    """Pour gérer les élèves"""
    permission_required = 'gerer_eleves'