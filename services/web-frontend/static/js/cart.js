/* Dolly & Sabby — cart interactions.
   All add / remove / delete actions go through the DRF endpoint
   POST /api/update-item/ which works for logged-in users (database order)
   and guests (the 'cart' cookie). */
(function () {
  'use strict';

  var UPDATE_URL = '/api/update-item/';
  var CART_URL = '/api/cart/';
  var busy = false;

  function csrf() {
    if (typeof getToken === 'function') {
      var t = getToken('csrftoken');
      if (t) return t;
    }
    var meta = document.querySelector('meta[name="csrf-token"]');
    if (meta && meta.content && meta.content !== 'NOTPROVIDED') {
      return meta.content;
    }
    return typeof csrftoken !== 'undefined' && csrftoken ? csrftoken : '';
  }

  var toastTimer;
  function toast(message, isError) {
    var el = document.getElementById('toast');
    if (!el) return;
    el.textContent = message;
    el.classList.toggle('error', !!isError);
    el.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.classList.remove('show'); }, 2200);
  }

  function updateBadge(count) {
    var badge = document.getElementById('cart-total');
    if (!badge || typeof count === 'undefined' || count === null) return;
    badge.textContent = count;
    badge.style.transform = 'scale(1.25)';
    setTimeout(function () { badge.style.transform = ''; }, 180);
  }

  function syncCartBadge() {
    fetch(CART_URL, { credentials: 'same-origin', cache: 'no-store' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (data) {
        if (data && typeof data.cartItems !== 'undefined') {
          var badge = document.getElementById('cart-total');
          if (badge) badge.textContent = data.cartItems;
        }
      })
      .catch(function () {});
  }

  function updateUserOrder(productId, action, trigger) {
    if (busy) return;
    busy = true;
    if (trigger) trigger.disabled = true;

    fetch(UPDATE_URL, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': csrf()
      },
      body: JSON.stringify({ productId: productId, action: action })
    })
      .then(function (response) {
        return response.json().catch(function () { return {}; }).then(function (data) {
          return { ok: response.ok, data: data };
        });
      })
      .then(function (result) {
        if (!result.ok) {
          busy = false;
          if (trigger) trigger.disabled = false;
          toast(result.data.detail || 'Could not update your cart.', true);
          return;
        }
        updateBadge(result.data.cartItems);

        var onCartPages = /\/(cart|checkout)\/?$/.test(window.location.pathname);
        if (onCartPages) {
          window.location.reload();
          return;
        }
        busy = false;
        if (trigger) trigger.disabled = false;
        if (action === 'add') toast('Added to cart (' + result.data.cartItems + ')');
      })
      .catch(function (err) {
        console.error('Cart update failed:', err);
        busy = false;
        if (trigger) trigger.disabled = false;
        toast('Could not update your cart. Please try again.', true);
      });
  }

  window.updateUserOrder = updateUserOrder;
  window.addCookieItem = function (productId, action) { updateUserOrder(productId, action); };

  document.addEventListener('click', function (e) {
    var btn = e.target.closest ? e.target.closest('.update-cart') : null;
    if (!btn) return;
    e.preventDefault();
    var productId = btn.dataset.product;
    var action = btn.dataset.action;
    if (!productId || !action) return;
    updateUserOrder(productId, action, btn.tagName === 'BUTTON' ? btn : null);
  });

  // Keep badge in sync if navigating back/forward via browser cache.
  window.addEventListener('pageshow', function (e) {
    if (e.persisted) syncCartBadge();
  });
})();
