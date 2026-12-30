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

  // The map of NetBox (MAPS_URL): with {lat} and {lon}, or a prefix for "lat,lon". Empty: no map
  function mapUrl(latitude, longitude) {
    var url = window.NETBOX_SITE_GEODATA_MAPS_URL;
    if (!url) {
      return "";
    }
    if (url.includes("{lat}") || url.includes("{lon}")) {
      return url.replaceAll("{lat}", latitude).replaceAll("{lon}", longitude);
    }
    return url + latitude + "," + longitude;
  }

  function newMapLink(text) {
    var link = document.createElement("a");
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = text;
    return link;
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
          var error = new Error((payload && payload.error) || "Lookup failed.");
          error.status = response.status;
          // Every provider answered, but none knows the address
          error.noResult = response.status === 404;
          error.providers = (payload && payload.providers) || [];
          error.cached = payload && payload.cached;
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
        throw new Error("not reachable from the browser (" + error.message + ")");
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
    var joined = new Error("No coordinates found. " + messages.join("; "));
    joined.providers = providers;
    joined.noResult = errors.every(function (error) {
      return error.noResult;
    });
    return joined;
  }

  // Ask the providers one by one from the browser.
  // The server evaluates each response, so the same checks apply.
  function lookupInBrowser(address, lookups, options, backendNext) {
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
          return postJson({
            address: lookup.address,
            original: address,
            provider: lookup.provider,
            payload: payload,
            bulk: options.bulk,
            site: options.site,
            region: options.region,
            // "Not found" counts only if every provider answered
            last:
              !backendNext &&
              index === lookups.length - 1 &&
              errors.every(function (error) {
                return error.noResult;
              }),
          });
        })
        .catch(function (error) {
          errors.push({
            message: lookup.title + ": " + error.message,
            noResult: error.noResult,
            providers: [lookup.title],
          });
          return next(index + 1);
        });
    }

    return next(0);
  }

  // onStatus gets a progress message; options: bulk; site or region
  function lookupAddress(address, options, onStatus) {
    var data = {
      address: address,
      bulk: options.bulk,
      site: options.site,
      region: options.region,
    };
    return postJson(data).then(function (result) {
      if (!result.browser_lookups) {
        return result;
      }
      onStatus("Asking from the browser...");
      var lookup = lookupInBrowser(address, result.browser_lookups, options, result.backend_next);
      if (!result.backend_next) {
        return lookup;
      }
      return lookup.catch(function (browserError) {
        onStatus("Asking from the server...");
        return retryWhenBusy(function () {
          data.source = "backend";
          return postJson(data);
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
    return error.providers && error.providers.length ? " (searched at: " + error.providers.join(", ") + ")" : "";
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
    button.innerText = "Get coordinates";

    var status = document.createElement("span");
    status.className = "ms-2 small text-muted";

    // Always for the coordinates in the fields, also if entered by hand
    var link = newMapLink("Map");
    link.id = "site-geocode-map";
    link.className = "ms-2 small";
    function updateLink() {
      var latitude = latitudeInput.value.trim();
      var longitude = longitudeInput.value.trim();
      link.href = mapUrl(encodeURIComponent(latitude), encodeURIComponent(longitude));
      link.hidden = !latitude || !longitude || !window.NETBOX_SITE_GEODATA_MAPS_URL;
    }
    latitudeInput.addEventListener("input", updateLink);
    longitudeInput.addEventListener("input", updateLink);
    updateLink();

    button.addEventListener("click", function () {
      var address = (addressInput.value || "").trim();
      if (!address) {
        updateStatus(status, "Enter a physical address first.", "error");
        return;
      }

      button.disabled = true;
      updateStatus(status, "Searching...", "info");

      var region = document.querySelector("select[name='region']");
      lookupAddress(address, { region: region && region.value }, function (message) {
        updateStatus(status, message, "info");
      })
        .then(function (result) {
          latitudeInput.value = result.latitude || "";
          longitudeInput.value = result.longitude || "";
          updateLink();
          updateStatus(
            status,
            (result.label ? "Found: " + result.label + "." : "Coordinates updated.") +
              " Please check." +
              (result.attribution ? " (" + result.attribution + ")" : ""),
            "success"
          );
        })
        .catch(function (error) {
          if (error.noResult) {
            updateStatus(
              status,
              "No coordinates found" + searchedAt(error) + ". Check or simplify the address.",
              "error"
            );
            status.title = error.message;
            return;
          }
          updateStatus(status, error.message || "Unknown error.", "error");
        })
        .finally(function () {
          button.disabled = false;
        });
    });

    wrapper.appendChild(button);
    wrapper.appendChild(status);
    wrapper.appendChild(link);
    longitudeInput.parentElement.appendChild(wrapper);
  }

  // Edit form: what the last search found, until the button is clicked
  function showLastResult() {
    var match = window.location.pathname.match(/\/dcim\/sites\/(\d+)\/edit\/$/);
    var status = document.querySelector("#site-geocode-button + span");
    if (!match || !status) {
      return;
    }
    fetch(window.NETBOX_SITE_GEODATA_ENDPOINT + "?site=" + match[1])
      .then(function (response) {
        return response.ok ? response.json() : {};
      })
      .then(function (result) {
        if (result.text && !status.textContent) {
          updateStatus(status, result.text, "info");
        }
      })
      .catch(function () {
        // Only a hint, the form works without it
      });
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

  // --- Site page: last result below the GPS coordinates ---

  function placeLastResult() {
    var note = document.getElementById("geodata-last-result");
    if (!note) {
      return;
    }
    var headers = document.querySelectorAll(".attr-table th");
    for (var i = 0; i < headers.length; i++) {
      if (headers[i].textContent.trim() === note.dataset.label) {
        headers[i].parentElement.querySelector("td").appendChild(note);
        note.hidden = false;
        return;
      }
    }
  }

  // --- Bulk page ---

  function runBulk(form) {
    var rows = Array.prototype.slice.call(form.querySelectorAll("tr[data-pk]"));
    var status = document.getElementById("geodata-bulk-status");
    var stop = document.getElementById("geodata-bulk-stop");
    var apply = document.getElementById("geodata-bulk-apply");
    var progress = document.getElementById("geodata-bulk-progress");
    var attribution = document.getElementById("geodata-attribution");
    var attributions = [];
    var interval = parseFloat(form.dataset.interval) * 1000 || 1500;
    var counts = { found: 0, missing: 0, cached: 0 };
    var failures = 0;
    var stopped = false;

    function updateApply() {
      apply.disabled = !form.querySelector("input[name='apply']:checked");
    }

    function showCoordinates(cell, latitude, longitude) {
      var text = latitude + ", " + longitude;
      var url = mapUrl(latitude, longitude);
      cell.textContent = url ? "" : text;
      if (url) {
        var link = newMapLink(text);
        link.href = url;
        cell.appendChild(link);
      }
    }

    // Great-circle distance
    function distance(latitude1, longitude1, latitude2, longitude2) {
      var rad = Math.PI / 180;
      var a =
        Math.pow(Math.sin(((latitude2 - latitude1) * rad) / 2), 2) +
        Math.cos(latitude1 * rad) *
          Math.cos(latitude2 * rad) *
          Math.pow(Math.sin(((longitude2 - longitude1) * rad) / 2), 2);
      var meters = 2 * 6371000 * Math.asin(Math.min(1, Math.sqrt(a)));
      return meters < 999.5 ? Math.round(meters) + " m" : (meters / 1000).toFixed(1) + " km";
    }

    // Small line below the content of a cell
    function addNote(cell, text) {
      var note = document.createElement("div");
      note.className = "text-muted small";
      note.textContent = text;
      cell.appendChild(note);
      return note;
    }

    // Where the result is from, and when if it was remembered
    function showSource(row, result) {
      var cell = row.querySelector(".geodata-source");
      cell.textContent = result.source || "";
      if (result.cached) {
        addNote(cell, "cached " + localTime(result.cached));
      }
      // The full attribution is below the table, once per provider
      if (result.attribution && attributions.indexOf(result.attribution) < 0) {
        attributions.push(result.attribution);
        attribution.textContent = "Data: " + attributions.join(", ");
      }
    }

    function localTime(timestamp) {
      // Local time as YYYY-MM-DD HH:MM; "sv" is the locale with this format
      return new Date(timestamp).toLocaleString("sv", { dateStyle: "short", timeStyle: "short" });
    }

    // Nominatim: one line per part, but the house number stays with the street. geoadmin: city on its own line
    function addressLines(label) {
      return label
        .replace(/(^|, )(\d{1,3}\s?[a-z]?), /i, "$1$2 ")
        .replace(/, /g, "\n")
        .replace(/ (\d{4} \D+)$/, "\n$1");
    }

    // One line per provider that was asked
    function showNotFound(cell, providers) {
      cell.textContent = "not found";
      providers.forEach(function (provider) {
        var icon = document.createElement("i");
        icon.className = "mdi mdi-close text-danger me-1";
        icon.setAttribute("aria-hidden", "true");
        addNote(cell, provider).prepend(icon);
      });
    }

    function showResult(row, result) {
      var data = row.dataset;
      var box = row.querySelector("input[name='apply']");
      row.querySelector(".geodata-label").textContent = addressLines(result.label);
      showSource(row, result);
      var known = data.latitude !== "" && data.longitude !== "";
      if (known && Number(data.latitude) === Number(result.latitude) && Number(data.longitude) === Number(result.longitude)) {
        row.querySelector(".geodata-new").textContent = "unchanged";
        return;
      }
      var cell = row.querySelector(".geodata-new");
      showCoordinates(cell, result.latitude, result.longitude);
      if (known) {
        addNote(cell, distance(data.latitude, data.longitude, result.latitude, result.longitude) + " from current");
      }
      box.value = [data.pk, result.latitude, result.longitude, data.stamp].join("|");
      box.disabled = false;
      box.checked = !known;
      updateApply();
    }

    function finish(message) {
      stop.disabled = true;
      progress.hidden = true;
      status.textContent =
        message +
        " Found: " +
        counts.found +
        ", not found: " +
        counts.missing +
        "." +
        (counts.cached ? " " + counts.cached + " from an earlier search." : "");
    }

    function next(index) {
      if (stopped) {
        finish("Stopped.");
        return;
      }
      if (index >= rows.length) {
        finish("Done.");
        return;
      }
      var row = rows[index];
      var label = row.querySelector(".geodata-label");
      status.textContent = "Searching " + (index + 1) + " of " + rows.length + "...";
      progress.firstElementChild.style.width = (100 * index) / rows.length + "%";
      var address = row.dataset.address.trim();
      if (!address) {
        label.textContent = "no address";
        counts.missing += 1;
        next(index + 1);
        return;
      }
      label.textContent = "...";
      var start = Date.now();
      var cached = false;
      retryWhenBusy(function () {
        return lookupAddress(address, { bulk: true, site: row.dataset.pk }, function () {});
      })
        .then(function (result) {
          failures = 0;
          counts.found += 1;
          cached = Boolean(result.cached);
          showResult(row, result);
        })
        .catch(function (error) {
          counts.missing += 1;
          cached = Boolean(error.cached);
          label.title = error.message;
          if (error.noResult) {
            failures = 0;
            showNotFound(label, error.providers);
            showSource(row, error);
            return;
          }
          label.textContent = error.message;
          failures += 1;
        })
        .then(function () {
          if (failures >= 3) {
            finish("Stopped after 3 errors in a row.");
            return;
          }
          counts.cached += cached ? 1 : 0;
          return wait(cached ? 0 : Math.max(0, interval - (Date.now() - start))).then(function () {
            next(index + 1);
          });
        });
    }

    form.addEventListener("change", updateApply);
    stop.addEventListener("click", function () {
      stopped = true;
      stop.disabled = true;
    });
    rows.forEach(function (row) {
      if (row.dataset.latitude !== "" && row.dataset.longitude !== "") {
        showCoordinates(row.querySelector(".geodata-current"), row.dataset.latitude, row.dataset.longitude);
      }
    });
    updateApply();
    next(0);
  }

  document.addEventListener("DOMContentLoaded", function () {
    if (!window.NETBOX_SITE_GEODATA_ENDPOINT) {
      return;
    }
    injectGeocodeButton();
    showLastResult();
    placeLastResult();
    var form = document.getElementById("geodata-bulk");
    if (form) {
      runBulk(form);
    }
  });
})();
