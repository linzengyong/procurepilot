(function () {
  "use strict";

  function revealDelayed() {
    var markers = document.querySelectorAll('[data-delayed="true"]');
    if (!markers.length) return;
    var delay = 800;
    var marker = document.querySelector('[data-testid="delayed-element"]');
    if (marker && marker.dataset.revealAfterMs) {
      delay = parseInt(marker.dataset.revealAfterMs, 10) || delay;
    }
    Array.prototype.forEach.call(markers, function (el) {
      window.setTimeout(function () {
        el.removeAttribute("hidden");
        el.removeAttribute("data-delayed");
      }, delay);
    });
  }

  function setupModal() {
    var modal = document.querySelector('[data-testid="blocking-modal"]');
    if (!modal) return;
    var delay = parseInt(modal.dataset.showAfterMs || "400", 10) || 400;
    window.setTimeout(function () {
      modal.removeAttribute("hidden");
    }, delay);
    var close = modal.querySelector('[data-testid="modal-close"]');
    if (close) {
      close.addEventListener("click", function () {
        modal.setAttribute("hidden", "");
      });
    }
  }

  function parseError(payload, fallback) {
    if (payload && payload.error) {
      return {
        type: payload.error.error_type || "error",
        message: payload.error.message || fallback
      };
    }
    return { type: "error", message: fallback };
  }

  function setupCheckout() {
    var form = document.querySelector('[data-testid="checkout-form"]');
    if (!form) return;
    var submit = form.querySelector('[data-testid="checkout-submit"]');
    var result = form.querySelector('[data-testid="checkout-result"]');
    var quoteDisplay = form.querySelector('[data-testid="quote-version"]');
    var totalDisplay = form.querySelector('[data-testid="checkout-total"]');
    var approvalDisplay = form.querySelector('[data-testid="approval-status"]');
    var draftIdInput = form.querySelector('[data-testid="draft-id"]');
    var keyInput = form.querySelector('[data-testid="idempotency-key"]');
    var hashInput = form.querySelector('[data-testid="payload-hash"]');
    var store = submit.dataset.store;
    var sku = form.querySelector('[data-testid="checkout-sku"]').value;
    var unitPrice = form.querySelector('[data-testid="checkout-unit-price"]').dataset.unitPrice;
    var qtyInput = form.querySelector('[data-testid="quantity-input"]');
    var sessionExpired = !!document.querySelector('[data-testid="session-expired"]');
    var busy = false;

    function showResult(type, message) {
      if (!result) return;
      result.textContent = type + ": " + message;
      result.dataset.errorType = type;
    }

    function updateTotal() {
      if (draftIdInput.value) return;
      var qty = parseInt(qtyInput.value, 10) || 1;
      if (totalDisplay) {
        totalDisplay.textContent = (parseFloat(unitPrice) * qty).toFixed(2);
      }
    }

    function clearDraft() {
      draftIdInput.value = "";
      keyInput.value = "";
      if (hashInput) hashInput.value = "";
      if (quoteDisplay) {
        quoteDisplay.textContent = "未创建草稿";
        quoteDisplay.dataset.quoteVersion = "0";
      }
      updateTotal();
    }

    Array.prototype.forEach.call(form.querySelectorAll("input, select"), function (field) {
      if (field.type === "hidden") return;
      field.addEventListener("input", function () {
        clearDraft();
      });
      field.addEventListener("change", function () {
        clearDraft();
      });
    });
    qtyInput.addEventListener("input", updateTotal);

    form.addEventListener("submit", async function (event) {
      event.preventDefault();
      if (sessionExpired) {
        showResult("session_expired", "会话已过期，请刷新页面后重试");
        return;
      }
      if (busy) return;
      busy = true;
      if (submit) submit.disabled = true;
      try {
        var qty = parseInt(qtyInput.value, 10) || 1;
        if (!draftIdInput.value) {
          var draftBody = {
            merchant_id: store,
            sku: sku,
            qty: qty,
            shipping: {
              recipient: form.querySelector('[data-testid="shipping-recipient"]').value.trim(),
              phone: form.querySelector('[data-testid="shipping-phone"]').value.trim(),
              address: form.querySelector('[data-testid="shipping-address"]').value.trim()
            },
            invoice: {
              type: form.querySelector('[data-testid="invoice-type"]').value,
              title: form.querySelector('[data-testid="invoice-title"]').value.trim(),
              tax_id: form.querySelector('[data-testid="invoice-tax-id"]').value.trim() || null
            }
          };
          var draftResp = await fetch("/api/drafts", {
            method: "POST",
            headers: { "Content-Type": "application/json", "Accept": "application/json" },
            body: JSON.stringify(draftBody)
          });
          var draftData = await draftResp.json();
          if (!draftResp.ok) {
            var draftErr = parseError(draftData, "创建草稿失败");
            showResult(draftErr.type, draftErr.message);
            return;
          }
          draftIdInput.value = draftData.draft_id;
          keyInput.value = draftData.idempotency_key;
          if (hashInput) hashInput.value = draftData.payload_hash;
          if (quoteDisplay) {
            quoteDisplay.textContent = "v" + draftData.quote_version;
            quoteDisplay.dataset.quoteVersion = String(draftData.quote_version);
          }
          if (totalDisplay) totalDisplay.textContent = draftData.expected_total;
          if (approvalDisplay) {
            approvalDisplay.textContent = "等待主管审批（需一次性审批令牌）";
            approvalDisplay.dataset.approvalStatus = "awaiting_approval";
          }
        }
        var orderBody = {
          draft_id: draftIdInput.value,
          quote_version: parseInt(quoteDisplay.dataset.quoteVersion, 10) || 1,
          expected_total: totalDisplay.textContent.trim(),
          idempotency_key: keyInput.value
        };
        var orderResp = await fetch("/api/orders", {
          method: "POST",
          headers: { "Content-Type": "application/json", "Accept": "application/json" },
          body: JSON.stringify(orderBody)
        });
        var orderData = await orderResp.json();
        if (orderResp.ok) {
          window.location.assign("/" + store + "/orders/" + orderData.order_id);
          return;
        }
        var orderErr = parseError(orderData, "提交订单失败");
        showResult(orderErr.type, orderErr.message);
      } catch (err) {
        showResult("network_error", "请求失败，请稍后重试");
      } finally {
        busy = false;
        if (submit && !sessionExpired) submit.disabled = false;
      }
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    revealDelayed();
    setupModal();
    setupCheckout();
  });
})();
