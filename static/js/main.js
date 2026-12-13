/* RupeeFlow — shared browser helpers: ₹ formatting, escaping, toasts, the
   modal and calls to the JSON API. app.js (the RupeeFlow page) uses window.RF. */
(function () {
    'use strict';

    var RF = (window.RF = window.RF || {});

    /** Indian Rupee formatter (en-IN), rounded to whole rupees: 125000 -> "₹1,25,000". */
    RF.formatINR = function (num) {
        var val = Math.round(Number(num) || 0);
        var sign = val < 0 ? '-' : '';
        return sign + '₹' + Math.abs(val).toLocaleString('en-IN');
    };

    /** Make text safe to put inside HTML (element content or a quoted attribute). */
    RF.escapeHtml = function (value) {
        return String(value)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    };

    /** Parse the JSON a page embeds in <script type="application/json" id="...">. */
    RF.readJSON = function (id) {
        var node = document.getElementById(id);
        if (!node) return null;
        try {
            return JSON.parse(node.textContent);
        } catch (err) {
            console.error('RupeeFlow: could not read #' + id, err);
            return null;
        }
    };

    RF.debounce = function (fn, wait) {
        var timer = null;
        return function () {
            var args = arguments;
            var self = this;
            clearTimeout(timer);
            timer = setTimeout(function () { fn.apply(self, args); }, wait);
        };
    };

    RF.reducedMotion = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);

    /* -------------------------------------------------------------- */
    /* JSON API                                                        */
    /* -------------------------------------------------------------- */

    function csrfToken() {
        var meta = document.querySelector('meta[name="csrf-token"]');
        return meta ? meta.content : '';
    }

    /**
     * Call the RupeeFlow API. `body` may be an object (sent as JSON) or a JSON string.
     * Resolves with the parsed response; rejects with an Error whose message can be shown.
     */
    RF.api = function (method, url, body, options) {
        var opts = options || {};
        var init = {
            method: method,
            credentials: 'same-origin',
            headers: { Accept: 'application/json', 'X-CSRF-Token': csrfToken() },
            keepalive: !!opts.keepalive,
            signal: opts.signal,
        };
        if (body !== undefined) {
            init.headers['Content-Type'] = 'application/json';
            init.body = typeof body === 'string' ? body : JSON.stringify(body);
        }
        return fetch(url, init).then(function (res) {
            if (res.status === 401) {
                window.location.href = '/login';
                throw new Error('Please sign in again.');
            }
            return res.json().catch(function () { return {}; }).then(function (data) {
                if (!res.ok || data.ok === false) {
                    throw new Error(data.error || 'Something went wrong (' + res.status + ').');
                }
                return data;
            });
        }, function (err) {
            if (err && err.name === 'AbortError') throw err;
            throw new Error('Could not reach RupeeFlow. Is the server still running?');
        });
    };

    /* -------------------------------------------------------------- */
    /* Toast Notification                                              */
    /* -------------------------------------------------------------- */

    var TOAST_MS = { success: 3000, info: 3000, error: 6000 };

    function dismissToast(toast) {
        if (toast.classList.contains('is-leaving')) return;
        toast.classList.add('is-leaving');
        setTimeout(function () { toast.remove(); }, 300);
    }

    function armToast(toast) {
        var match = toast.className.match(/toast--(\w+)/);
        var kind = match ? match[1] : 'info';
        toast.addEventListener('click', function () { dismissToast(toast); });
        setTimeout(function () { dismissToast(toast); }, TOAST_MS[kind] || 3000);
    }

    RF.showToast = function (message, type) {
        var kind = type || 'success';
        var stack = document.getElementById('toast-container');
        if (!stack) return;
        var toast = document.createElement('div');
        toast.className = 'toast toast--' + kind;
        toast.setAttribute('role', kind === 'error' ? 'alert' : 'status');
        toast.textContent = message;
        stack.appendChild(toast);
        armToast(toast);
    };

    document.querySelectorAll('#toast-container .toast').forEach(armToast);

    /* -------------------------------------------------------------- */
    /* Modal Helpers                                                   */
    /* -------------------------------------------------------------- */

    var backdrop = document.getElementById('modal-backdrop');
    var content = document.getElementById('modal-content');
    var onModalClose = null;
    var focusBeforeModal = null;

    /** Open the modal with `html` (escape any user text first). `onClose` runs when it closes. */
    RF.openModal = function (html, onClose) {
        if (!backdrop) return;
        if (onModalClose) RF.closeModal();
        focusBeforeModal = document.activeElement;
        onModalClose = onClose || null;
        content.innerHTML = html;
        backdrop.hidden = false;
        var first = content.querySelector('input, select, textarea, button');
        if (first) first.focus();
    };

    RF.closeModal = function () {
        if (!backdrop || backdrop.hidden) return;
        backdrop.hidden = true;
        content.innerHTML = '';
        var callback = onModalClose;
        onModalClose = null;
        if (callback) callback();
        if (focusBeforeModal && typeof focusBeforeModal.focus === 'function') focusBeforeModal.focus();
    };

    if (backdrop) {
        backdrop.addEventListener('click', function (event) {
            if (event.target === backdrop) RF.closeModal();
        });
        content.addEventListener('click', function (event) {
            if (event.target.closest('[data-close-modal]')) RF.closeModal();
        });
        document.addEventListener('keydown', function (event) {
            if (event.key === 'Escape' && !backdrop.hidden) RF.closeModal();
        });
    }

    /**
     * Ask for confirmation in the modal. Resolves true for the confirm button,
     * false for Cancel, Escape or a click outside.
     * options: { title, text, ok, tone: 'danger' | 'indigo' | 'primary' }
     */
    RF.confirm = function (options) {
        return new Promise(function (resolve) {
            var answer = false;
            RF.openModal(
                '<h3 class="modal-title modal-title--tight">' + RF.escapeHtml(options.title || 'Are you sure?') + '</h3>' +
                '<p class="modal-text">' + RF.escapeHtml(options.text || '') + '</p>' +
                '<div class="modal-actions">' +
                '<button type="button" class="btn btn--secondary btn--sm" data-close-modal>Cancel</button>' +
                '<button type="button" class="btn btn--' + (options.tone || 'danger') + ' btn--sm" data-confirm-ok>' +
                RF.escapeHtml(options.ok || 'Yes, continue') + '</button>' +
                '</div>',
                function () { resolve(answer); }
            );
            content.querySelector('[data-confirm-ok]').addEventListener('click', function () {
                answer = true;
                RF.closeModal();
            });
        });
    };
})();
