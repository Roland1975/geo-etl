# tools/mixins/toggle_aliases/__init__.py

from tools.mixins.toggle_aliases.mixin_alias_parser import AliasParserMixin
from tools.mixins.toggle_aliases.mixin_cli_actions import ToggleCliActionsMixin
from tools.mixins.toggle_aliases.mixin_lineage_pinning import LineagePinningMixin
from tools.mixins.toggle_aliases.mixin_override_builder import OverrideBuilderMixin
from tools.mixins.toggle_aliases.mixin_parent_pin_resolver import ParentPinResolverMixin
from tools.mixins.toggle_aliases.mixin_stage_resolver import (
    StageFallbackResolverMixin,
)

_normalize_execution_order = AliasParserMixin._normalize_execution_order
parse_aliases = AliasParserMixin.parse_aliases
parse_stages = AliasParserMixin.parse_aliases
_resolve_override_param = StageFallbackResolverMixin._resolve_override_param
_resolve_stage_fallback = StageFallbackResolverMixin._resolve_stage_fallback
build_override_sections = OverrideBuilderMixin.build_override_sections
resolve_lineage_pinning_overrides = LineagePinningMixin.resolve_lineage_pinning_overrides
resolve_cli_run_pin = ParentPinResolverMixin.resolve_cli_run_pin
resolve_parent_run_override = ParentPinResolverMixin.resolve_parent_run_override
inject_parent_run_into_override = ParentPinResolverMixin.inject_parent_run_into_override

__all__ = [
    "AliasParserMixin",
    "StageFallbackResolverMixin",
    "OverrideBuilderMixin",
    "LineagePinningMixin",
    "ParentPinResolverMixin",
    "ToggleCliActionsMixin",
    "_normalize_execution_order",
    "parse_aliases",
    "parse_stages",
    "_resolve_override_param",
    "_resolve_stage_fallback",
    "build_override_sections",
    "resolve_lineage_pinning_overrides",
    "resolve_cli_run_pin",
    "resolve_parent_run_override",
    "inject_parent_run_into_override",
]