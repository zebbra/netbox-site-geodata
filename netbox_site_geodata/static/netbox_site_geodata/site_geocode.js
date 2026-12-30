(function () {
  "use strict";

  function getCsrfToken() {
    var hiddenInput = document.querySelector("input[name='csrfmiddlewaretoken']");
    if (hiddenInput && hiddenInput.value) {
      return hiddenInput.value;
    }

    var match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : "";
  }

  function wait(milliseconds) {
    return new Promise(function (resolve) {
      setTimeout(resolve, milliseconds);
    });
  }

  // --- Lookup, for the form and the bulk page ---

  function postJson(data) {
    return fetch(window.NETBOX_SITE_GEODATA_ENDPOINT, {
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
          error.status = response.status;
          // Every provider answered, but none knows the address
          error.noResult = response.status === 404;
          error.providers = (payload && payload.providers) || [];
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

  function joinErrors(errors) {
    var providers = [];
    errors.forEach(function (error) {
      error.providers.forEach(function (provider) {
        if (providers.indexOf(provider) < 0) {
          providers.push(provider);
        }
      });
    });
    var messages = errors.map(function (error) {
      return error.message;
    });
    var joined = new Error("Keine Geodaten gefunden. " + messages.join("; "));
    joined.providers = providers;
    joined.noResult = errors.every(function (error) {
      return error.noResult;
    });
    return joined;
  }

  // Ask the providers one by one from the browser.
  // The server evaluates each response, so the same checks apply.
  function lookupInBrowser(lookups, bulk) {
    var errors = [];

    function next(index) {
      if (index >= lookups.length) {
        return Promise.reject(joinErrors(errors));
      }
      var lookup = lookups[index];
      // Second try without the building name: keep the limit of 1 request per second
      var pause = index > 0 && lookups[index - 1].provider === lookup.provider ? 1500 : 0;
      return wait(pause)
        .then(function () {
          return fetchProvider(lookup.url);
        })
        .then(function (payload) {
          return postJson({ address: lookup.address, provider: lookup.provider, payload: payload, bulk: bulk });
        })
        .catch(function (error) {
          errors.push({
            message: lookup.provider + ": " + error.message,
            noResult: error.noResult,
            providers: [lookup.provider],
          });
          return next(index + 1);
        });
    }

    return next(0);
  }

  // onStatus gets a progress message
  function lookupAddress(address, bulk, onStatus) {
    return postJson({ address: address, bulk: bulk }).then(function (result) {
      if (!result.browser_lookups) {
        return result;
      }
      onStatus("Hole Geodaten über den Browser...");
      var lookup = lookupInBrowser(result.browser_lookups, bulk);
      if (!result.backend_next) {
        return lookup;
      }
      return lookup.catch(function (browserError) {
        onStatus("Hole Geodaten über den Server...");
        return retryWhenBusy(function () {
          return postJson({ address: address, source: "backend", bulk: bulk });
        }).catch(function (error) {
          var failure = new Error(browserError.message + " Server: " + error.message);
          failure.noResult = error.noResult;
          failure.providers = error.providers || [];
          throw failure;
        });
      });
    });
  }

  // 429: another bulk lookup is running, the limits are for all users together
  function retryWhenBusy(request) {
    return request().catch(function (error) {
      if (error.status !== 429) {
        throw error;
      }
      return wait(500).then(function () {
        return retryWhenBusy(request);
      });
    });
  }

  function searchedAt(error) {
    return error.providers && error.providers.length ? " (gesucht bei: " + error.providers.join(", ") + ")" : "";
  }

  // --- Button on the add and edit form ---

  function isSiteEditPage() {
    var path = window.location.pathname || "";
    if (!path.includes("/dcim/sites/")) {
      return false;
    }
    return path.endsWith("/add/") || path.endsWith("/edit/");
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

  function buildButtonUI(latitudeInput, longitudeInput, addressInput) {
    if (document.getElementById("site-geocode-button")) {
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

      lookupAddress(address, false, function (message) {
        updateStatus(status, message, "info");
      })
        .then(function (result) {
          latitudeInput.value = result.latitude || "";
          longitudeInput.value = result.longitude || "";
          updateStatus(
            status,
            (result.label ? "Gefunden: " + result.label + "." : "Koordinaten aktualisiert.") +
              " Bitte prüfen." +
              (result.attribution ? " (" + result.attribution + ")" : ""),
            "success"
          );
        })
        .catch(function (error) {
          if (error.noResult) {
            updateStatus(
              status,
              "Keine Geodaten gefunden" + searchedAt(error) + ". Adresse prüfen oder vereinfachen.",
              "error"
            );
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

  // --- Bulk page ---

  function runBulk(form) {
    var rows = Array.prototype.slice.call(form.querySelectorAll("tr[data-pk]"));
    var status = document.getElementById("geodata-bulk-status");
    var stop = document.getElementById("geodata-bulk-stop");
    var apply = document.getElementById("geodata-bulk-apply");
    var interval = parseFloat(form.dataset.interval) * 1000 || 1500;
    var counts = { found: 0, missing: 0 };
    var failures = 0;
    var stopped = false;

    function updateApply() {
      apply.disabled = !form.querySelector("input[name='apply']:checked");
    }

    function showResult(row, result) {
      var data = row.dataset;
      var box = row.querySelector("input[name='apply']");
      row.querySelector(".geodata-label").textContent =
        result.label + (result.attribution ? " (" + result.attribution + ")" : "");
      var known = data.latitude !== "" && data.longitude !== "";
      if (known && Number(data.latitude) === Number(result.latitude) && Number(data.longitude) === Number(result.longitude)) {
        row.querySelector(".geodata-new").textContent = "unverändert";
        return;
      }
      row.querySelector(".geodata-new").textContent = result.latitude + ", " + result.longitude;
      box.value = [data.pk, result.latitude, result.longitude, data.stamp].join("|");
      box.disabled = false;
      box.checked = !known;
      updateApply();
    }

    function finish(message) {
      stop.disabled = true;
      status.textContent = message + " Gefunden: " + counts.found + ", ohne Treffer: " + counts.missing + ".";
    }

    function next(index) {
      if (stopped) {
        finish("Gestoppt.");
        return;
      }
      if (index >= rows.length) {
        finish("Fertig.");
        return;
      }
      var row = rows[index];
      var label = row.querySelector(".geodata-label");
      status.textContent = "Suche " + (index + 1) + " von " + rows.length + "...";
      var address = row.dataset.address.trim();
      if (!address) {
        label.textContent = "keine Adresse";
        counts.missing += 1;
        next(index + 1);
        return;
      }
      label.textContent = "...";
      var start = Date.now();
      retryWhenBusy(function () {
        return lookupAddress(address, true, function () {});
      })
        .then(function (result) {
          failures = 0;
          counts.found += 1;
          showResult(row, result);
        })
        .catch(function (error) {
          counts.missing += 1;
          label.title = error.message;
          if (error.noResult) {
            failures = 0;
            label.textContent = "nichts gefunden" + searchedAt(error);
            return;
          }
          label.textContent = error.message;
          failures += 1;
        })
        .then(function () {
          if (failures >= 3) {
            finish("Abgebrochen nach 3 Fehlern in Folge.");
            return;
          }
          return wait(Math.max(0, interval - (Date.now() - start))).then(function () {
            next(index + 1);
          });
        });
    }

    form.addEventListener("change", updateApply);
    stop.addEventListener("click", function () {
      stopped = true;
      stop.disabled = true;
    });
    next(0);
  }

  document.addEventListener("DOMContentLoaded", function () {
    if (!window.NETBOX_SITE_GEODATA_ENDPOINT) {
      return;
    }
    injectGeocodeButton();
    var form = document.getElementById("geodata-bulk");
    if (form) {
      runBulk(form);
    }
  });
})();
