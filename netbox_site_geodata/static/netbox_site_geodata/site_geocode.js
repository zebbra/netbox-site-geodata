(function () {
  "use strict";

  var NO_RESULT_HINT =
    "Keine Geodaten gefunden. Adresse prüfen und vereinfachen: nur Strasse Nr. und PLZ Ort, ohne Gebäudename. " +
    "Danach die Adresse mit Ctrl+Z zurücksetzen und speichern.";

  function isSiteEditPage() {
    var path = window.location.pathname || "";
    if (!path.includes("/dcim/sites/")) {
      return false;
    }
    return path.endsWith("/add/") || path.endsWith("/edit/");
  }

  function getCsrfToken() {
    var hiddenInput = document.querySelector("input[name='csrfmiddlewaretoken']");
    if (hiddenInput && hiddenInput.value) {
      return hiddenInput.value;
    }

    var match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : "";
  }

  function updateStatus(statusEl, message, type) {
    statusEl.textContent = message || "";
    statusEl.title = "";
    statusEl.className = "ms-2 small";
    if (type === "success") {
      statusEl.classList.add("text-success");
    } else if (type === "error") {
      statusEl.classList.add("text-danger");
    } else if (type === "info") {
      statusEl.classList.add("text-muted");
    }
  }

  function postJson(endpoint, data) {
    return fetch(endpoint, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": getCsrfToken(),
        "X-Requested-With": "XMLHttpRequest",
      },
      body: JSON.stringify(data),
    }).then(function (response) {
      return response.json().then(function (payload) {
        if (!response.ok) {
          var error = new Error((payload && payload.error) || "Geocoding fehlgeschlagen.");
          error.noResult = response.status === 404;
          throw error;
        }
        return payload;
      });
    });
  }

  function fetchProvider(url) {
    var controller = new AbortController();
    var timer = setTimeout(function () {
      controller.abort();
    }, 8000);
    return fetch(url, { credentials: "omit", referrerPolicy: "no-referrer", signal: controller.signal })
      .then(function (response) {
        if (!response.ok) {
          throw new Error("HTTP " + response.status);
        }
        return response.json();
      })
      .catch(function (error) {
        throw new Error("Vom Browser nicht erreichbar (" + error.message + ")");
      })
      .finally(function () {
        clearTimeout(timer);
      });
  }

  // Ask the providers one by one from the browser.
  // The server evaluates each response, so the same checks apply.
  function lookupInBrowser(endpoint, address, lookups, errors) {
    if (!lookups.length) {
      var failure = new Error(
        "Keine Geodaten gefunden. " +
          errors
            .map(function (error) {
              return error.message;
            })
            .join("; ")
      );
      // Only if every provider answered; otherwise the technical reason matters
      failure.noResult = errors.every(function (error) {
        return error.noResult;
      });
      return Promise.reject(failure);
    }
    var lookup = lookups[0];
    return fetchProvider(lookup.url)
      .then(function (payload) {
        return postJson(endpoint, { address: address, provider: lookup.provider, payload: payload });
      })
      .catch(function (error) {
        return lookupInBrowser(
          endpoint,
          address,
          lookups.slice(1),
          errors.concat({ message: lookup.provider + ": " + error.message, noResult: error.noResult })
        );
      });
  }

  function buildButtonUI(latitudeInput, longitudeInput, addressInput) {
    if (document.getElementById("site-geocode-button")) {
      return;
    }

    var endpoint = window.NETBOX_SITE_GEODATA_ENDPOINT;
    if (!endpoint) {
      return;
    }

    var wrapper = document.createElement("div");
    wrapper.className = "mt-2 d-flex align-items-center";

    var button = document.createElement("button");
    button.id = "site-geocode-button";
    button.type = "button";
    button.className = "btn btn-outline-primary btn-sm";
    button.innerText = "Geodaten holen";

    var status = document.createElement("span");
    status.className = "ms-2 small text-muted";

    button.addEventListener("click", function () {
      var address = (addressInput.value || "").trim();
      if (!address) {
        updateStatus(status, "Bitte zuerst eine Adresse eintragen.", "error");
        return;
      }

      button.disabled = true;
      updateStatus(status, "Hole Geodaten...", "info");

      postJson(endpoint, { address: address })
        .then(function (result) {
          if (result.browser_lookups) {
            updateStatus(status, "Hole Geodaten über den Browser...", "info");
            var lookup = lookupInBrowser(endpoint, address, result.browser_lookups, []);
            if (!result.backend_next) {
              return lookup;
            }
            return lookup.catch(function (browserError) {
              updateStatus(status, "Hole Geodaten über den Server...", "info");
              return postJson(endpoint, { address: address, source: "backend" }).catch(function (error) {
                var failure = new Error(browserError.message + " Server: " + error.message);
                failure.noResult = error.noResult;
                throw failure;
              });
            });
          }
          return result;
        })
        .then(function (result) {
          latitudeInput.value = result.latitude || "";
          longitudeInput.value = result.longitude || "";
          var label = result.label;
          updateStatus(
            status,
            (label ? "Gefunden: " + label + ". Bitte prüfen." : "Koordinaten aktualisiert. Bitte prüfen.") +
              (result.attribution ? " (" + result.attribution + ")" : ""),
            "success"
          );
        })
        .catch(function (error) {
          if (error.noResult) {
            updateStatus(status, NO_RESULT_HINT, "error");
            status.title = error.message;
            return;
          }
          updateStatus(status, error.message || "Unbekannter Fehler beim Geocoding.", "error");
        })
        .finally(function () {
          button.disabled = false;
        });
    });

    wrapper.appendChild(button);
    wrapper.appendChild(status);
    longitudeInput.parentElement.appendChild(wrapper);
  }

  function injectGeocodeButton() {
    if (!isSiteEditPage()) {
      return;
    }

    var latitudeInput = document.querySelector("input[name='latitude']");
    var longitudeInput = document.querySelector("input[name='longitude']");
    var addressInput =
      document.querySelector("textarea[name='physical_address']") ||
      document.querySelector("input[name='physical_address']");

    if (!latitudeInput || !longitudeInput || !addressInput) {
      return;
    }

    buildButtonUI(latitudeInput, longitudeInput, addressInput);
  }

  document.addEventListener("DOMContentLoaded", injectGeocodeButton);
})();
