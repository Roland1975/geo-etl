/* config/static/js/site.js */
/* [BUILDER-SITE-02] Minimal progressive enhancement for isfyou.com (strict ES5, offline-safe) */
(function () {
  'use strict';
  var links = document.querySelectorAll('a[data-external="true"]');
  for (var i = 0; i < links.length; i++) {
    links[i].setAttribute('rel', 'noopener noreferrer');
  }
})();
