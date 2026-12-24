/* config/static/js/site.js */
/* [BUILDER-SITE-02] Minimal progressive enhancement for isfyou.com (strict ES5, offline-safe) */
(function () {
  'use strict';

  function mergeRelTokens(existingRel) {
    var raw = (existingRel || '').split(/\s+/);
    var tokens = [];
    var seen = [];
    var i;
    var token;
    var lowered;

    for (i = 0; i < raw.length; i++) {
      token = raw[i];
      if (!token) {
        continue;
      }
      lowered = token.toLowerCase();
      if (seen.indexOf(lowered) === -1) {
        seen.push(lowered);
        tokens.push(token);
      }
    }

    var required = ['noopener', 'noreferrer'];
    for (i = 0; i < required.length; i++) {
      if (seen.indexOf(required[i]) === -1) {
        seen.push(required[i]);
        tokens.push(required[i]);
      }
    }

    return tokens.join(' ');
  }

  var links = document.querySelectorAll('a[target="_blank"], a[data-external="true"]');
  for (var j = 0; j < links.length; j++) {
    links[j].setAttribute('rel', mergeRelTokens(links[j].getAttribute('rel') || ''));
  }
})();
