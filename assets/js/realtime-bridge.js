/*
 * Puente de Supabase Realtime para Chatly (Iteración 6).
 *
 * Se carga en el <head> desde `Chatly.py` y expone `window.ChatlyRealtime`.
 * El componente `Chatly/components/realtime_bridge.py` crea el cliente de
 * `@supabase/supabase-js` (los imports resuelven desde el bundle de Vite) y
 * llama a `init(cliente, { apiBase })`.
 *
 * Responsabilidades (docs/realtime-events.md §3.2, §4, §5, §6, §7 y §10):
 * - Registrar la pestaña en `POST /api/realtime/register` para recibir push.
 * - Renovar el JWT (~cada 9 min, Q61) y aplicarlo con `setAuth`.
 * - Suscribir topics privados: conversaciones (Postgres Changes + Broadcast
 *   `typing`), `notifications:user:<uid>`, `presence:user:<uid>` y
 *   `discover:global`.
 * - Enviar a `POST /api/realtime/ingest` SOLO identificadores: nunca usa el
 *   payload como fuente de verdad (architecture.md §4.3).
 * - Reconexión con backoff 1/2/4/8/16/30 s y resincronización por ingest.
 *
 * Este archivo no interpreta reglas de negocio: los avisos se reflejan en el
 * estado vía backend y la fuente de verdad siempre es la API.
 */
(function () {
  "use strict";

  var REFRESH_INTERVAL_MS = 9 * 60 * 1000; // JWT de ~10 min (Q61)
  var TYPING_TTL_MS = 5000; // expiración del indicador (Q77)
  var TYPING_MIN_INTERVAL_MS = 1000; // máximo 1 evento/segundo (Q96)
  var BACKOFFS_MS = [1000, 2000, 4000, 8000, 16000, 30000];
  var INGEST_RETRIES = 3;

  var client = null;
  var rawApiBase = "";
  var accessToken = "";
  var actorId = "";
  var sessionKey = "";
  var refreshTimer = 0;
  var bootstrapped = false;

  var conversationIds = [];
  var activeId = "";
  var channels = {}; // topic -> estado del canal
  var typingOthers = {}; // conversationId -> { userId: {expiresAt, timer} }
  var typingSentFor = ""; // conversación con is_typing:true pendiente de cerrar
  var typingLastSentAt = 0;
  var typingIdleTimer = 0;
  var ingestQueue = [];
  var ingestBusy = false;
  var watchedPresence = {}; // userId -> true (terceros observados en Descubrir)
  var pendingPresence = []; // ids pedidos antes de que el puente terminara de iniciar
  var MAX_WATCHED_PRESENCE = 20; // límite de canales de terceros simultáneos

  function apiBase() {
    if (!rawApiBase) {
      return "";
    }
    try {
      var url = new URL(rawApiBase);
      url.hostname = window.location.hostname;
      return url.origin;
    } catch (error) {
      return rawApiBase.replace(/\/$/, "");
    }
  }

  function api(path, options) {
    var config = options || {};
    var init = {
      method: config.method || "GET",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
    };
    if (config.body) {
      init.body = JSON.stringify(config.body);
    }
    return fetch(apiBase() + path, init).then(function (response) {
      return response.text().then(function (text) {
        var body = {};
        if (text) {
          try {
            body = JSON.parse(text);
          } catch (error) {
            body = {};
          }
        }
        return { status: response.status, body: body };
      });
    });
  }

  function decodeJwtSub(token) {
    try {
      var payload = token.split(".")[1];
      payload = payload.replace(/-/g, "+").replace(/_/g, "/");
      while (payload.length % 4 !== 0) {
        payload += "=";
      }
      return JSON.parse(atob(payload)).sub || "";
    } catch (error) {
      return "";
    }
  }

  function waitForClientToken(callback, attempts) {
    var token = null;
    try {
      token = window.sessionStorage.getItem("token");
    } catch (error) {
      token = null;
    }
    if (token) {
      callback(token);
      return;
    }
    if ((attempts || 0) >= 50) {
      return;
    }
    window.setTimeout(function () {
      waitForClientToken(callback, (attempts || 0) + 1);
    }, 100);
  }

  function registerTab() {
    waitForClientToken(function (token) {
      api("/api/realtime/register", { method: "POST", body: { client_token: token } })
        .then(function (result) {
          if (result.status === 401) {
            refreshAuth();
          }
        })
        .catch(function () {});
    });
  }

  function refreshAuth(done, resubscribe) {
    api("/api/auth/refresh", { method: "POST" })
      .then(function (result) {
        if (result.status !== 200 || !result.body || !result.body.access_token) {
          if (typeof done === "function") {
            done(false);
          }
          return;
        }
        accessToken = result.body.access_token;
        actorId = decodeJwtSub(accessToken);
        if (client) {
          client.realtime.setAuth(accessToken);
        }
        // Renovar el token no debe re-suscribir todos los canales: un fallo
        // persistente de un canal reabriría los demás en cada reintento y
        // produciría un bucle de refresh/register. Solo la inicialización y
        // las reconexiones explícitas vuelven a suscribir.
        if (resubscribe !== false) {
          subscribeBaseChannels();
          conversationIds.forEach(subscribeConversation);
          if (activeId) {
            subscribeConversation(activeId);
          }
        }
        if (pendingPresence.length) {
          watchPresence(pendingPresence);
        }
        scheduleRefresh();
        if (typeof done === "function") {
          done(true);
        }
      })
      .catch(function () {
        if (typeof done === "function") {
          done(false);
        }
      });
  }

  function tokenIsFresh(token) {
    try {
      var payload = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
      while (payload.length % 4 !== 0) {
        payload += "=";
      }
      var expiresAt = Number(JSON.parse(atob(payload)).exp || 0) * 1000;
      return expiresAt > Date.now() + 30000;
    } catch (error) {
      return false;
    }
  }

  function getAccessToken() {
    return new Promise(function (resolve, reject) {
      if (accessToken && tokenIsFresh(accessToken)) {
        resolve(accessToken);
        return;
      }
      refreshAuth(function (ok) {
        if (ok && accessToken) {
          resolve(accessToken);
        } else {
          reject(new Error("session"));
        }
      }, false);
    });
  }

  function uploadAvatar(file) {
    var extensions = {
      "image/jpeg": "jpg",
      "image/png": "png",
      "image/webp": "webp",
    };
    if (!file || !extensions[file.type] || file.size <= 0 || file.size > 2 * 1024 * 1024) {
      var invalid = new Error("invalid_avatar");
      invalid.code = "invalid_avatar";
      return Promise.reject(invalid);
    }

    return getAccessToken().then(function (token) {
      if (!client || !client.storage) {
        throw new Error("storage_unavailable");
      }
      var userId = actorId || decodeJwtSub(token);
      var objectId = window.crypto && window.crypto.randomUUID
        ? window.crypto.randomUUID()
        : "";
      if (!userId || !objectId) {
        throw new Error("session");
      }
      var objectPath = userId + "/" + objectId + "." + extensions[file.type];
      return client.storage
        .from("avatars")
        .upload(objectPath, file, {
          cacheControl: "600",
          contentType: file.type,
          upsert: false,
        })
        .then(function (result) {
          if (result.error) {
            throw new Error("storage_upload_failed");
          }
          return api("/api/me/avatar", {
            method: "POST",
            body: { object_path: objectPath },
          });
        });
    });
  }

  function scheduleRefresh() {
    if (refreshTimer) {
      window.clearTimeout(refreshTimer);
    }
    refreshTimer = window.setTimeout(function () {
      refreshAuth(undefined, false);
    }, REFRESH_INTERVAL_MS);
  }

  // ------------------------------------------------------------- canales

  function channelState(topic, kind) {
    if (!channels[topic]) {
      channels[topic] = { topic: topic, kind: kind, channel: null, backoff: 0, timer: 0 };
    }
    return channels[topic];
  }

  function connect(state) {
    if (!client || !actorId) {
      return;
    }
    if (state.timer) {
      window.clearTimeout(state.timer);
      state.timer = 0;
    }
    if (state.channel) {
      var previous = state.channel;
      // Se anula ANTES de remover: el callback "CLOSED" del canal retirado
      // llegaría después y dispararía scheduleReconnect en bucle.
      state.channel = null;
      client.removeChannel(previous);
    }
    var channel = client.channel(state.topic, { config: { private: true } });
    state.channel = channel;

    if (state.kind === "conversation") {
      attachConversationHandlers(channel, state.topic.slice("conversation:".length));
    } else if (state.kind === "notifications") {
      channel.on("broadcast", { event: "*" }, function (message) {
        reportNotification(message.event, message.payload || {});
      });
    } else if (state.kind === "discover") {
      channel.on("broadcast", { event: "*" }, function (message) {
        reportNotification(message.event, message.payload || {});
      });
    } else if (state.kind === "presence") {
      // El track ocurre al confirmar la suscripción (§6: solo el propietario
      // publica; una entrada por pestaña con clave user_id:session_key).
    }

    channel.subscribe(function (status) {
      // Un canal reemplazado o eliminado a propósito ya no es state.channel;
      // sus callbacks (p. ej. "CLOSED" al removerlo) no deben reconectar.
      if (state.channel !== channel) {
        return;
      }
      if (status === "SUBSCRIBED") {
        state.backoff = 0;
        if (state.kind === "presence") {
          channel.track({
            user_id: actorId,
            session_key: sessionKey,
            online_at: new Date().toISOString(),
          });
        }
        if (state.kind === "conversation") {
          var id = state.topic.slice("conversation:".length);
          // Resincronización tras reconectar (§10): el ingest de membresía
          // devuelve los últimos 50 mensajes y el resumen de la bandeja.
          enqueueIngest({
            conversation_id: id,
            kind: "membership",
            event: "UPDATE",
            entity_id: id,
            sent_at: new Date().toISOString(),
          });
        }
        return;
      }
      if (status === "CHANNEL_ERROR" || status === "TIMED_OUT" || status === "CLOSED") {
        scheduleReconnect(state);
      }
    });
    state.channel = channel;
  }

  function scheduleReconnect(state) {
    if (state.timer || !client) {
      return;
    }
    var delay = BACKOFFS_MS[Math.min(state.backoff, BACKOFFS_MS.length - 1)];
    state.backoff = Math.min(state.backoff + 1, BACKOFFS_MS.length - 1);
    state.timer = window.setTimeout(function () {
      state.timer = 0;
      registerTab();
      refreshAuth(function () {
        connect(state);
      }, false);
    }, delay);
  }

  function subscribeBaseChannels() {
    if (!client || !actorId) {
      return;
    }
    connect(channelState("notifications:user:" + actorId, "notifications"));
    connect(channelState("presence:user:" + actorId, "presence"));
    connect(channelState("discover:global", "discover"));
  }

  function subscribeConversation(conversationId) {
    if (!conversationId) {
      return;
    }
    connect(channelState("conversation:" + conversationId, "conversation"));
  }

  function unsubscribeConversation(conversationId) {
    var topic = "conversation:" + conversationId;
    var state = channels[topic];
    if (!state) {
      return;
    }
    if (state.timer) {
      window.clearTimeout(state.timer);
    }
    if (state.channel && client) {
      var channel = state.channel;
      // Igual que en connect(): anular antes de remover para que el
      // callback "CLOSED" no programe una reconexión del canal eliminado.
      state.channel = null;
      client.removeChannel(channel);
    }
    delete channels[topic];
  }

  function attachConversationHandlers(channel, conversationId) {
    var changes = [
      { event: "INSERT", schema: "public", table: "mensajes", filter: "conversacion_id=eq." + conversationId },
      { event: "UPDATE", schema: "public", table: "mensajes", filter: "conversacion_id=eq." + conversationId },
      { event: "INSERT", schema: "public", table: "reacciones_mensaje" },
      { event: "UPDATE", schema: "public", table: "reacciones_mensaje" },
      { event: "INSERT", schema: "public", table: "encuestas", filter: "conversacion_id=eq." + conversationId },
      { event: "UPDATE", schema: "public", table: "encuestas", filter: "conversacion_id=eq." + conversationId },
      { event: "INSERT", schema: "public", table: "opciones_encuesta" },
      { event: "UPDATE", schema: "public", table: "opciones_encuesta" },
      { event: "INSERT", schema: "public", table: "votos_encuesta" },
      { event: "UPDATE", schema: "public", table: "votos_encuesta" },
      { event: "INSERT", schema: "public", table: "miembros_conversacion", filter: "conversacion_id=eq." + conversationId },
      { event: "UPDATE", schema: "public", table: "miembros_conversacion", filter: "conversacion_id=eq." + conversationId },
      { event: "UPDATE", schema: "public", table: "conversaciones", filter: "id=eq." + conversationId },
    ];
    changes.forEach(function (config) {
      channel.on("postgres_changes", config, function (payload) {
        handlePostgresChange(conversationId, payload);
      });
    });
    channel.on("broadcast", { event: "typing" }, function (message) {
      handleTypingReceived(conversationId, message.payload || {});
    });
  }

  function handlePostgresChange(activeConversationId, payload) {
    var table = payload.table;
    var row = payload.new && payload.new.id ? payload.new : payload.old || {};
    var kind = null;
    var entityId = row.id || "";
    var conversationId = activeConversationId;
    var messageId = "";
    if (table === "mensajes") {
      kind = "message";
      messageId = entityId;
    } else if (table === "reacciones_mensaje") {
      kind = "reaction";
      messageId = row.mensaje_id || "";
      // La fila de reacción no trae conversación: el backend la resuelve
      // al releer la entidad bajo RLS (ingest §9).
      conversationId = "";
    } else if (table === "encuestas") {
      kind = "poll";
      messageId = row.mensaje_id || "";
      conversationId = row.conversacion_id || activeConversationId;
    } else if (table === "opciones_encuesta") {
      kind = "poll_option";
      // Sin `conversacion_id` en la fila: el backend la resuelve bajo RLS.
      conversationId = "";
    } else if (table === "votos_encuesta") {
      kind = "poll_vote";
      // Sin `conversacion_id` en la fila: el backend la resuelve bajo RLS.
      conversationId = "";
    } else if (table === "miembros_conversacion") {
      kind = "membership";
    } else if (table === "conversaciones") {
      kind = "conversation";
      conversationId = entityId;
    } else {
      return;
    }
    if (!entityId) {
      return;
    }
    var body = {
      kind: kind,
      event: payload.eventType,
      entity_id: entityId,
      sent_at: payload.commit_timestamp || new Date().toISOString(),
    };
    if (conversationId) {
      body.conversation_id = conversationId;
    }
    if (messageId) {
      body.message_id = messageId;
    }
    if (kind === "message" && conversationId === activeId && payload.eventType === "INSERT") {
      body.viewport = isNearBottom() ? "bottom" : "away";
    }
    enqueueIngest(body);
    if (kind === "message" && conversationId === activeId && payload.eventType === "INSERT") {
      markVisibleRead(conversationId, messageId);
    }
  }

  // -------------------------------------------------------------- ingest

  function enqueueIngest(body) {
    ingestQueue.push(body);
    if (ingestQueue.length > 200) {
      ingestQueue.splice(0, ingestQueue.length - 200);
    }
    drainIngest();
  }

  function drainIngest() {
    if (ingestBusy || !ingestQueue.length) {
      return;
    }
    ingestBusy = true;
    var body = ingestQueue.shift();
    sendIngest(body, 0);
  }

  function sendIngest(body, attempt) {
    api("/api/realtime/ingest", { method: "POST", body: body })
      .then(function (result) {
        if (result.status === 401 && attempt === 0) {
          refreshAuth(function () {
            sendIngest(body, attempt + 1);
          }, false);
          return;
        }
        finishIngest();
      })
      .catch(function () {
        if (attempt < INGEST_RETRIES) {
          window.setTimeout(function () {
            sendIngest(body, attempt + 1);
          }, BACKOFFS_MS[Math.min(attempt, BACKOFFS_MS.length - 1)]);
          return;
        }
        finishIngest();
      });
  }

  function finishIngest() {
    ingestBusy = false;
    if (ingestQueue.length) {
      drainIngest();
    }
  }

  // ---------------------------------------------------------- typing

  function handleTypingReceived(conversationId, payload) {
    var userId = payload.user_id || "";
    if (!userId || userId === actorId) {
      return;
    }
    var state = typingOthers[conversationId];
    if (!state) {
      state = {};
      typingOthers[conversationId] = state;
    }
    var isTyping = payload.is_typing !== false;
    var entry = state[userId];
    if (entry && entry.timer) {
      window.clearTimeout(entry.timer);
    }
    if (!isTyping) {
      delete state[userId];
    } else {
      state[userId] = {
        expiresAt: Date.now() + TYPING_TTL_MS,
        timer: window.setTimeout(function () {
          delete typingOthers[conversationId][userId];
          reportTyping(conversationId);
        }, TYPING_TTL_MS),
      };
    }
    reportTyping(conversationId);
  }

  function reportTyping(conversationId) {
    var state = typingOthers[conversationId] || {};
    var userIds = Object.keys(state);
    api("/api/realtime/typing", {
      method: "POST",
      body: { conversation_id: conversationId, user_ids: userIds },
    }).catch(function () {});
  }

  function typing(text) {
    if (!client || !actorId || !activeId) {
      return;
    }
    var wantsTyping = Boolean(String(text || "").trim());
    if (!wantsTyping) {
      if (typingIdleTimer) {
        window.clearTimeout(typingIdleTimer);
        typingIdleTimer = 0;
      }
      if (typingSentFor) {
        sendTypingSignal(typingSentFor, false);
      }
      return;
    }
    if (typingIdleTimer) {
      window.clearTimeout(typingIdleTimer);
    }
    typingIdleTimer = window.setTimeout(function () {
      typingIdleTimer = 0;
      if (typingSentFor) {
        sendTypingSignal(typingSentFor, false);
      }
    }, TYPING_TTL_MS);
    var now = Date.now();
    if (typingSentFor === activeId && now - typingLastSentAt < TYPING_MIN_INTERVAL_MS) {
      return;
    }
    sendTypingSignal(activeId, true);
  }

  function sendTypingSignal(conversationId, isTyping) {
    typingLastSentAt = Date.now();
    typingSentFor = isTyping ? conversationId : "";
    var channelState = channels["conversation:" + conversationId];
    if (!channelState || !channelState.channel) {
      return;
    }
    channelState.channel
      .send({
        type: "broadcast",
        event: "typing",
        payload: {
          conversation_id: conversationId,
          user_id: actorId,
          is_typing: isTyping,
          sent_at: new Date().toISOString(),
        },
      })
      .catch(function () {});
  }

  // ------------------------------------------- lectura y avisos sociales

  function isNearBottom() {
    var box = document.querySelector(".chatly-chat__messages");
    if (!box) {
      return false;
    }
    return box.scrollHeight - box.scrollTop - box.clientHeight < 120;
  }

  function markVisibleRead(conversationId, messageId) {
    if (document.visibilityState !== "visible" || !messageId) {
      return;
    }
    api("/api/conversations/" + conversationId + "/read", {
      method: "POST",
      body: { message_id: messageId },
    })
      .then(function () {
        if (isNearBottom()) {
          scrollToBottomSoon();
        }
      })
      .catch(function () {});
  }

  function scrollToBottomSoon() {
    var attempts = 0;
    var tryScroll = function () {
      var box = document.querySelector(".chatly-chat__messages");
      if (!box || ++attempts > 30) {
        return;
      }
      if (box.scrollHeight <= box.clientHeight + 10) {
        window.setTimeout(tryScroll, 100);
        return;
      }
      box.scrollTop = box.scrollHeight;
    };
    window.setTimeout(tryScroll, 50);
  }

  function reportNotification(event, payload) {
    api("/api/realtime/notifications", { method: "POST", body: { event: event, payload: payload } }).catch(
      function () {}
    );
    if (event === "conversation.access_revoked" && payload && payload.conversation_id) {
      conversationIds = conversationIds.filter(function (id) {
        return id !== payload.conversation_id;
      });
      if (activeId === payload.conversation_id) {
        activeId = "";
      }
      unsubscribeConversation(payload.conversation_id);
    }
  }

  // ------------------------------------------------ Presence de terceros
  // Descubrir observa `presence:user:<uid>` de perfiles públicos (Q173, §3.2).
  // RLS solo entrega los canales autorizados; aquí se refleja el indicador.

  function reportPresence(userId, online) {
    api("/api/realtime/presence", {
      method: "POST",
      body: { user_id: userId, online: online },
    }).catch(function () {});
  }

  function attachPresenceHandlers(channel, userId) {
    function sync() {
      // `presenceState()` se indexa por la clave de presencia (un UUID de
      // Phoenix), no por user_id: hay que mirar los metadatos de cada entrada.
      var presenceState = channel.presenceState() || {};
      var online = Object.keys(presenceState).some(function (key) {
        var entries = presenceState[key] || [];
        return entries.some(function (entry) {
          return entry && entry.user_id === userId;
        });
      });
      reportPresence(userId, online);
    }
    channel.on("presence", { event: "sync" }, sync);
    channel.on("presence", { event: "join" }, sync);
    channel.on("presence", { event: "leave" }, sync);
  }

  function watchPresence(userIds) {
    pendingPresence = (userIds || []).slice(0, MAX_WATCHED_PRESENCE);
    if (!client || !actorId) {
      // Descubrir puede pedir la observación antes de que termine el init;
      // se aplica en cuanto `refreshAuth` fija actorId (ver init).
      return;
    }
    var wanted = pendingPresence;
    Object.keys(watchedPresence).forEach(function (userId) {
      if (wanted.indexOf(userId) === -1) {
        var topic = "presence:user:" + userId;
        var state = channels[topic];
        if (state && state.channel) {
          client.removeChannel(state.channel);
        }
        delete channels[topic];
        delete watchedPresence[userId];
        reportPresence(userId, false);
      }
    });
    wanted.forEach(function (userId) {
      if (watchedPresence[userId] || userId === actorId) {
        return;
      }
      var state = channelState("presence:user:" + userId, "presence-remote");
      watchedPresence[userId] = true;
      if (state.channel) {
        return;
      }
      var channel = client.channel(state.topic, { config: { private: true } });
      attachPresenceHandlers(channel, userId);
      channel.subscribe(function (status) {
        if (status === "SUBSCRIBED") {
          state.backoff = 0;
          return;
        }
        if (status === "CHANNEL_ERROR" || status === "TIMED_OUT" || status === "CLOSED") {
          scheduleReconnect(state);
        }
      });
      state.channel = channel;
    });
  }

  // ------------------------------------------------------------ API

  var configRequested = false;
  var wasConnected = false;

  // realtime-js 2.x no expone `onOpen`; la API pública para observar la salud
  // de la conexión es `onHeartbeat` ("sent" | "ok" | "error" | "timeout" |
  // "disconnected"). Se renueva el JWT al pasar de desconectado a `ok`, no en
  // cada latido: `scheduleRefresh` reprograma su temporizador, así que
  // llamarlo en cada heartbeat lo pospondría indefinidamente.
  function watchConnection() {
    if (!client || !client.realtime || typeof client.realtime.onHeartbeat !== "function") {
      return;
    }
    client.realtime.onHeartbeat(function (status) {
      if (status === "ok") {
        if (!wasConnected) {
          wasConnected = true;
          scheduleRefresh();
        }
        return;
      }
      if (status === "error" || status === "timeout" || status === "disconnected") {
        wasConnected = false;
      }
    });
  }

  function readConfig(createClientFn, options) {
    api("/api/config")
      .then(function (result) {
        var config = result.body || {};
        if (result.status !== 200 || !config.supabase_url || !config.supabase_publishable_key) {
          console.error("Realtime: /api/config no devolvió la configuración de Supabase", result);
          return;
        }
        var supabaseClient = null;
        try {
          supabaseClient = createClientFn(config.supabase_url, config.supabase_publishable_key, {
            accessToken: function () {
              return window.ChatlyRealtime.getAccessToken();
            },
          });
        } catch (error) {
          console.error("Realtime: no se pudo crear el cliente de Supabase", error);
          return;
        }
        window.ChatlyRealtime.init(supabaseClient, options);
      })
      .catch(function (error) {
        console.error("Realtime: no se pudo leer /api/config", error);
      });
  }

  window.ChatlyRealtime = {
    /**
     * Crea el cliente desde la configuración pública servida en runtime.
     *
     * `createClient` llega desde el bundle de Vite (lo importa el hook del
     * componente Reflex); URL y publishable key se piden a `GET /api/config`
     * para no grabar en el JS los marcadores ficticios del build de Docker.
     */
    initFromConfig: function (createClientFn, options) {
      if (bootstrapped || configRequested) {
        return;
      }
      if (typeof createClientFn !== "function") {
        console.error("Realtime: createClient no está disponible en el bundle");
        return;
      }
      configRequested = true;
      rawApiBase = (options && options.apiBase) || "";
      readConfig(createClientFn, options);
    },
    init: function (supabaseClient, options) {
      if (bootstrapped) {
        return;
      }
      client = supabaseClient;
      rawApiBase = (options && options.apiBase) || "";
      sessionKey = "tab-" + Math.random().toString(36).slice(2) + Date.now().toString(36);
      bootstrapped = true;
      registerTab();
      refreshAuth();
      watchConnection();
    },
    setConversations: function (ids) {
      var wanted = (ids || []).slice();
      conversationIds.forEach(function (id) {
        if (wanted.indexOf(id) === -1 && id !== activeId) {
          unsubscribeConversation(id);
        }
      });
      wanted.forEach(function (id) {
        subscribeConversation(id);
      });
      conversationIds = wanted;
    },
    setActiveConversation: function (id) {
      var next = id || "";
      if (next === activeId) {
        subscribeConversation(next);
        return;
      }
      if (typingIdleTimer) {
        window.clearTimeout(typingIdleTimer);
        typingIdleTimer = 0;
      }
      if (typingSentFor) {
        sendTypingSignal(typingSentFor, false);
      }
      typingOthers = {};
      activeId = next;
      if (next) {
        subscribeConversation(next);
      }
    },
    typing: typing,
    watchPresence: watchPresence,
    getAccessToken: getAccessToken,
    uploadAvatar: uploadAvatar,
    shutdown: function () {
      if (refreshTimer) {
        window.clearTimeout(refreshTimer);
        refreshTimer = 0;
      }
      if (typingIdleTimer) {
        window.clearTimeout(typingIdleTimer);
        typingIdleTimer = 0;
      }
      Object.keys(channels).forEach(function (topic) {
        unsubscribeConversation(topic.slice("conversation:".length));
      });
      if (client) {
        client.removeAllChannels();
      }
      channels = {};
      typingOthers = {};
      conversationIds = [];
      activeId = "";
      watchedPresence = {};
      accessToken = "";
      actorId = "";
      wasConnected = false;
      bootstrapped = false;
      configRequested = false;
    },
  };
})();
