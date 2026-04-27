(function () {
  const db = window.SmartEduckaOfflineDB;
  if (!db) return;

  const state = {
    syncing: false,
  };

  function csrfToken() {
    return document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '';
  }

  async function fetchJson(url, options) {
    const response = await fetch(url, Object.assign({
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': csrfToken(),
      },
    }, options || {}));
    if (!response.ok) {
      const text = await response.text();
      throw new Error(text || `HTTP ${response.status}`);
    }
    return response.json();
  }

  function notify(message, kind) {
    const event = new CustomEvent('smart-educka-offline-message', { detail: { message, kind: kind || 'info' } });
    window.dispatchEvent(event);
    const target = document.querySelector('[data-offline-flash]');
    if (target) {
      target.className = `alert alert-${kind || 'info'} mb-3`;
      target.textContent = message;
      target.hidden = false;
    }
  }

  async function updateStatus() {
    const online = navigator.onLine;
    const count = await db.pendingCount().catch(() => 0);
    document.querySelectorAll('[data-offline-status]').forEach((el) => {
      el.classList.toggle('is-online', online);
      el.classList.toggle('is-offline', !online);
      el.innerHTML = online
        ? '<i class="bi bi-wifi"></i><span>En ligne</span>'
        : '<i class="bi bi-wifi-off"></i><span>Hors ligne</span>';
    });
    document.querySelectorAll('[data-offline-pending-count]').forEach((el) => {
      el.textContent = String(count);
      el.hidden = count === 0;
    });
    document.querySelectorAll('[data-offline-banner]').forEach((el) => {
      el.classList.toggle('is-visible', !online);
    });
  }

  async function bootstrapNow() {
    const payload = await fetchJson('/api/sync/bootstrap-data/');
    await db.storeBootstrap(payload);
    await updateStatus();
    notify('Donnees hors ligne actualisees.', 'success');
    return payload;
  }

  async function syncNow() {
    if (state.syncing) return;
    if (!navigator.onLine) {
      notify('Connexion indisponible. Les donnees restent en attente.', 'warning');
      return;
    }
    state.syncing = true;
    document.querySelectorAll('[data-offline-sync-now]').forEach((button) => { button.disabled = true; });
    try {
      const operations = await db.pendingOperations();
      if (operations.length > 0) {
        const result = await fetchJson('/api/sync/push/', {
          method: 'POST',
          body: JSON.stringify({ operations }),
        });
        await db.markResults(result.results || []);
      }
      await bootstrapNow();
      notify('Synchronisation terminee.', 'success');
    } catch (error) {
      notify(`Synchronisation impossible: ${error.message}`, 'danger');
    } finally {
      state.syncing = false;
      document.querySelectorAll('[data-offline-sync-now]').forEach((button) => { button.disabled = false; });
      await updateStatus();
    }
  }

  function formDataObject(form) {
    const data = new FormData(form);
    return Object.fromEntries(data.entries());
  }

  function rowsFromPrefixedInputs(form, prefix) {
    return Array.from(form.querySelectorAll(`[name^="${prefix}"]`)).map((input) => {
      const eleveId = input.name.replace(prefix, '');
      const motifSelect = form.querySelector(`[name="mt_${eleveId}"]`);
      const motifFree = form.querySelector(`[name="mc_${eleveId}"]`);
      const motifType = motifSelect ? motifSelect.value : '';
      return {
        eleve_id: Number(eleveId),
        heures: input.value,
        est_justifiee: !!form.querySelector(`[name="j_${eleveId}"]`)?.checked,
        motif: motifType === '__other__' ? (motifFree?.value || '') : (motifType || motifFree?.value || ''),
      };
    });
  }

  function noteRows(form) {
    return Array.from(form.querySelectorAll('[name^="note_"]'))
      .map((input) => ({ eleve_id: Number(input.name.replace('note_', '')), note: input.value }))
      .filter((row) => row.note !== '');
  }

  async function provisionalPaymentPayload(form) {
    const data = formDataObject(form);
    const caisseId = form.dataset.caisseId || 'CAISSE01';
    const payload = {
      provisional_receipt_number: db.nextProvisionalReceipt(caisseId),
      id_eleve: Number(form.dataset.eleveId),
      nom_eleve: form.dataset.eleveNom || '',
      classe: form.dataset.classe || '',
      annee_scolaire_id: Number(form.dataset.anneeId || 0) || null,
      id_ecole: Number(form.dataset.ecoleId || 0) || null,
      montant: data.montant,
      mode_paiement: data.mode || 'ESPECES',
      type_paiement: 'Paiement scolarite',
      modalite_paiement: form.dataset.modaliteId || '',
      date_paiement_local: new Date().toISOString().slice(0, 10),
      caisse_id: caisseId,
      user_id: Number(form.dataset.userId || 0) || null,
      device_id: db.deviceId(),
      status: 'PENDING_SYNC',
    };
    payload.payload_hash = await db.sha256(payload);
    return payload;
  }

  function printProvisionalReceipt(payload) {
    const receipt = window.open('', '_blank', 'noopener,noreferrer,width=720,height=840');
    if (!receipt) return;
    receipt.document.write(`<!doctype html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <title>${payload.provisional_receipt_number}</title>
  <style>
    body { font-family: Arial, sans-serif; color: #111827; padding: 24px; }
    .receipt { border: 2px solid #92400e; padding: 22px; max-width: 640px; margin: auto; }
    .status { background: #fffbeb; border: 1px solid #f59e0b; color: #92400e; padding: 10px; font-weight: 800; text-align: center; margin: 16px 0; }
    .row { display: flex; justify-content: space-between; border-bottom: 1px solid #e5e7eb; padding: 8px 0; gap: 16px; }
    .small { color: #6b7280; font-size: 12px; margin-top: 20px; }
  </style>
</head>
<body>
  <div class="receipt">
    <h1>Smart-Educka</h1>
    <div class="status">REÇU PROVISOIRE — EN ATTENTE DE SYNCHRONISATION</div>
    <div class="row"><strong>Numero provisoire</strong><span>${payload.provisional_receipt_number}</span></div>
    <div class="row"><strong>Eleve</strong><span>${payload.nom_eleve}</span></div>
    <div class="row"><strong>Classe</strong><span>${payload.classe || '-'}</span></div>
    <div class="row"><strong>Montant</strong><span>${payload.montant} FCFA</span></div>
    <div class="row"><strong>Mode</strong><span>${payload.mode_paiement}</span></div>
    <div class="row"><strong>Date locale</strong><span>${payload.date_paiement_local}</span></div>
    <div class="row"><strong>Poste</strong><span>${payload.device_id}</span></div>
    <p class="small">Le reçu officiel sera disponible uniquement apres synchronisation et validation du serveur.</p>
  </div>
  <script>window.print();<\/script>
</body>
</html>`);
    receipt.document.close();
  }

  async function handleOfflineSubmit(event) {
    const form = event.target;
    const entity = form.dataset.offlineEntity;
    if (!entity || navigator.onLine) return;
    event.preventDefault();

    try {
      let queued;
      if (entity === 'EVALUATION') {
        const data = formDataObject(form);
        queued = await db.queueEvaluation({
          libelle_evaluation: data.libelle_evaluation,
          type_evaluation: data.type_evaluation,
          date_evaluation: data.date_evaluation,
          classe_de_cour_id: Number(data.classe_de_cour),
          soumatiere_id: Number(data.soumatiere),
          periode_id: Number(data.periode),
          coef_evaluation: data.coef_evaluation,
          bareme: data.bareme,
        });
        notify('Evaluation enregistree hors ligne.', 'warning');
      } else if (entity === 'GRADE') {
        queued = await db.queueGrades({
          evaluation_id: Number(form.dataset.evaluationId),
          notes: noteRows(form),
        });
        notify('Notes enregistrees hors ligne.', 'warning');
      } else if (entity === 'ABSENCE') {
        queued = await db.queueAbsences({
          classe_id: Number(form.dataset.classeId || form.querySelector('[name="classe_id"]')?.value),
          periode_id: Number(form.dataset.periodeId || form.querySelector('[name="periode_id"]')?.value),
          date_absence: form.dataset.dateAbsence || form.querySelector('[name="date_absence"]')?.value,
          absences: rowsFromPrefixedInputs(form, 'h_'),
        });
        notify('Absences enregistrees hors ligne.', 'warning');
      } else if (entity === 'PAYMENT') {
        const payload = await provisionalPaymentPayload(form);
        queued = await db.queuePayment(payload);
        printProvisionalReceipt(payload);
        notify('Paiement garde hors ligne avec recu provisoire.', 'warning');
      }
      if (queued && 'serviceWorker' in navigator && 'SyncManager' in window) {
        const registration = await navigator.serviceWorker.ready;
        await registration.sync.register('smart-educka-sync');
      }
      await updateStatus();
    } catch (error) {
      notify(`Enregistrement local impossible: ${error.message}`, 'danger');
    }
  }

  function registerServiceWorker() {
    if (!('serviceWorker' in navigator)) return;
    navigator.serviceWorker.register('/service-worker.js', { scope: '/' }).catch(() => {});
    navigator.serviceWorker.addEventListener('message', (event) => {
      if (event.data && event.data.type === 'SMART_EDUCKA_BACKGROUND_SYNC') {
        syncNow();
      }
    });
  }

  function bindUi() {
    document.addEventListener('submit', handleOfflineSubmit);
    document.querySelectorAll('[data-offline-sync-now]').forEach((button) => {
      button.addEventListener('click', syncNow);
    });
    document.querySelectorAll('[data-offline-bootstrap-now]').forEach((button) => {
      button.addEventListener('click', bootstrapNow);
    });
    window.addEventListener('online', () => {
      updateStatus();
      syncNow();
    });
    window.addEventListener('offline', updateStatus);
    updateStatus();
    if (navigator.onLine && !localStorage.getItem('smartEducka:lastBootstrapAt')) {
      bootstrapNow().catch(() => {});
    }
  }

  registerServiceWorker();
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', bindUi);
  } else {
    bindUi();
  }

  window.SmartEduckaOffline = {
    bootstrapNow,
    syncNow,
    updateStatus,
    printProvisionalReceipt,
  };
})();
