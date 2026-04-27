(function () {
  const DB_NAME = 'smart_educka_offline';
  const DB_VERSION = 1;

  const STORE_CONFIG = {
    students: { keyPath: 'id' },
    classes: { keyPath: 'id' },
    teachers: { keyPath: 'id' },
    subjects: { keyPath: 'id' },
    subsubjects: { keyPath: 'id' },
    periods: { keyPath: 'id' },
    school_years: { keyPath: 'id' },
    school_info: { keyPath: 'id' },
    timetable_cache: { keyPath: 'id' },
    fees: { keyPath: 'id' },
    payment_modalities: { keyPath: 'id' },
    payment_balances: { keyPath: 'eleve_id' },
    payments: { keyPath: 'id' },
    evaluations: { keyPath: 'id' },
    notes: { keyPath: 'id' },
    absences: { keyPath: 'id' },
    offline_grades: { keyPath: 'local_id' },
    offline_absences: { keyPath: 'local_id' },
    offline_evaluations: { keyPath: 'local_id' },
    offline_payments: { keyPath: 'local_id' },
    sync_queue: { keyPath: 'id' },
    sync_logs: { keyPath: 'id' },
  };

  let dbPromise = null;

  function nowIso() {
    return new Date().toISOString();
  }

  function uuid(prefix) {
    const cryptoObj = window.crypto || window.msCrypto;
    if (cryptoObj && cryptoObj.randomUUID) {
      return `${prefix}-${cryptoObj.randomUUID()}`;
    }
    return `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  }

  function openDB() {
    if (dbPromise) return dbPromise;
    dbPromise = new Promise((resolve, reject) => {
      const request = indexedDB.open(DB_NAME, DB_VERSION);
      request.onupgradeneeded = () => {
        const db = request.result;
        Object.entries(STORE_CONFIG).forEach(([name, config]) => {
          if (!db.objectStoreNames.contains(name)) {
            const store = db.createObjectStore(name, config);
            if (name === 'sync_queue') {
              store.createIndex('status', 'status', { unique: false });
              store.createIndex('entity_type', 'entity_type', { unique: false });
              store.createIndex('created_at', 'created_at', { unique: false });
            }
          }
        });
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    return dbPromise;
  }

  async function tx(storeNames, mode, callback) {
    const db = await openDB();
    return new Promise((resolve, reject) => {
      const transaction = db.transaction(storeNames, mode);
      const stores = Array.isArray(storeNames)
        ? Object.fromEntries(storeNames.map((name) => [name, transaction.objectStore(name)]))
        : transaction.objectStore(storeNames);
      let callbackResult;
      transaction.oncomplete = () => resolve(callbackResult);
      transaction.onerror = () => reject(transaction.error);
      transaction.onabort = () => reject(transaction.error);
      callbackResult = callback(stores);
    });
  }

  function requestToPromise(request) {
    return new Promise((resolve, reject) => {
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
  }

  async function put(storeName, value) {
    await tx(storeName, 'readwrite', (store) => store.put(value));
    return value;
  }

  async function putMany(storeName, values) {
    if (!Array.isArray(values)) return [];
    await tx(storeName, 'readwrite', (store) => {
      values.forEach((value) => store.put(value));
    });
    return values;
  }

  async function getAll(storeName) {
    const db = await openDB();
    const transaction = db.transaction(storeName, 'readonly');
    return requestToPromise(transaction.objectStore(storeName).getAll());
  }

  async function pendingOperations() {
    const operations = await getAll('sync_queue');
    return operations
      .filter((item) => ['PENDING', 'ERROR', 'CONFLICT'].includes(item.status))
      .sort((a, b) => String(a.created_at).localeCompare(String(b.created_at)));
  }

  async function pendingCount() {
    return (await pendingOperations()).length;
  }

  async function addToQueue(entityType, payload, options) {
    const opts = options || {};
    const localId = opts.localId || payload.local_id || uuid(entityType.toLowerCase());
    const id = opts.operationId || uuid('op');
    const item = {
      id,
      operation_type: opts.operationType || 'CREATE',
      entity_type: entityType,
      local_entity_id: localId,
      payload_json: Object.assign({}, payload, { local_id: localId }),
      status: 'PENDING',
      retry_count: 0,
      last_error: '',
      created_at: nowIso(),
      updated_at: nowIso(),
    };
    await put('sync_queue', item);
    return item;
  }

  async function queueEvaluation(payload) {
    const localId = payload.local_id || uuid('evaluation');
    await put('offline_evaluations', Object.assign({}, payload, { local_id: localId, status: 'PENDING_SYNC', created_at: nowIso(), updated_at: nowIso() }));
    return addToQueue('EVALUATION', payload, { localId });
  }

  async function queueGrades(payload) {
    const localId = payload.local_id || uuid('grades');
    await put('offline_grades', Object.assign({}, payload, { local_id: localId, status: 'PENDING_SYNC', created_at: nowIso(), updated_at: nowIso() }));
    return addToQueue('GRADE', payload, { localId });
  }

  async function queueAbsences(payload) {
    const localId = payload.local_id || uuid('absences');
    await put('offline_absences', Object.assign({}, payload, { local_id: localId, status: 'PENDING_SYNC', created_at: nowIso(), updated_at: nowIso() }));
    return addToQueue('ABSENCE', payload, { localId });
  }

  async function queuePayment(payload) {
    const localId = payload.local_id || uuid('payment');
    const stored = Object.assign({}, payload, {
      local_id: localId,
      status: 'PENDING_SYNC',
      created_at: nowIso(),
      updated_at: nowIso(),
    });
    await put('offline_payments', stored);
    return addToQueue('PAYMENT', stored, { localId });
  }

  async function markResults(results) {
    const db = await openDB();
    const transaction = db.transaction(['sync_queue', 'sync_logs', 'offline_payments', 'offline_evaluations', 'offline_grades', 'offline_absences'], 'readwrite');
    const queue = transaction.objectStore('sync_queue');
    const logs = transaction.objectStore('sync_logs');
    const payments = transaction.objectStore('offline_payments');
    const evaluations = transaction.objectStore('offline_evaluations');
    const grades = transaction.objectStore('offline_grades');
    const absences = transaction.objectStore('offline_absences');

    await Promise.all((results || []).map(async (result) => {
      const operation = await requestToPromise(queue.get(result.operation_id));
      if (!operation) return;
      const status = ['SYNCED', 'DUPLICATE'].includes(result.status) ? 'DONE' : result.status;
      operation.status = status;
      operation.last_error = result.message || '';
      operation.updated_at = nowIso();
      if (status !== 'DONE') {
        operation.retry_count = (operation.retry_count || 0) + 1;
      }
      queue.put(operation);
      logs.put(Object.assign({ id: uuid('log'), created_at: nowIso() }, result));

      const localId = result.local_entity_id;
      if (operation.entity_type === 'PAYMENT' && localId) {
        const item = await requestToPromise(payments.get(localId));
        if (item) {
          item.status = status === 'DONE' ? 'SYNCED' : status;
          item.server_payment_id = result.server_payment_id || item.server_payment_id || null;
          item.official_receipt_number = result.official_receipt_number || item.official_receipt_number || '';
          item.updated_at = nowIso();
          payments.put(item);
        }
      }
      if (operation.entity_type === 'EVALUATION' && localId) {
        const item = await requestToPromise(evaluations.get(localId));
        if (item) {
          item.status = status === 'DONE' ? 'SYNCED' : status;
          item.server_evaluation_id = result.server_evaluation_id || result.server_id || item.server_evaluation_id || null;
          item.updated_at = nowIso();
          evaluations.put(item);
        }
      }
      if (operation.entity_type === 'GRADE' && localId) {
        const item = await requestToPromise(grades.get(localId));
        if (item) {
          item.status = status === 'DONE' ? 'SYNCED' : status;
          item.updated_at = nowIso();
          grades.put(item);
        }
      }
      if (operation.entity_type === 'ABSENCE' && localId) {
        const item = await requestToPromise(absences.get(localId));
        if (item) {
          item.status = status === 'DONE' ? 'SYNCED' : status;
          item.updated_at = nowIso();
          absences.put(item);
        }
      }
    }));

    return new Promise((resolve, reject) => {
      transaction.oncomplete = () => resolve(results);
      transaction.onerror = () => reject(transaction.error);
    });
  }

  async function storeBootstrap(data) {
    if (!data) return data;
    if (data.school_info) await put('school_info', data.school_info);
    await putMany('school_years', data.school_years || []);
    await putMany('classes', data.classes || []);
    await putMany('students', data.students || []);
    await putMany('teachers', data.teachers || []);
    await putMany('subjects', data.subjects || []);
    await putMany('subsubjects', data.subsubjects || []);
    await putMany('periods', data.periods || []);
    await putMany('evaluations', data.evaluations || []);
    await putMany('notes', data.notes || []);
    await putMany('absences', data.absences || []);
    await putMany('fees', data.fees || []);
    await putMany('payment_modalities', data.payment_modalities || []);
    await putMany('payment_balances', data.payment_balances || []);
    await putMany('payments', data.payments || []);
    if (data.timetable_cache) {
      await put('timetable_cache', Object.assign({ id: 'active' }, data.timetable_cache));
    }
    localStorage.setItem('smartEducka:lastBootstrapAt', nowIso());
    return data;
  }

  async function sha256(payload) {
    const normalized = JSON.stringify(payload, Object.keys(payload).sort());
    if (!window.crypto || !window.crypto.subtle) {
      return String(hashCode(normalized));
    }
    const buffer = await window.crypto.subtle.digest('SHA-256', new TextEncoder().encode(normalized));
    return Array.from(new Uint8Array(buffer)).map((b) => b.toString(16).padStart(2, '0')).join('');
  }

  function hashCode(value) {
    let hash = 0;
    for (let i = 0; i < value.length; i += 1) {
      hash = ((hash << 5) - hash) + value.charCodeAt(i);
      hash |= 0;
    }
    return hash;
  }

  function deviceId() {
    let value = localStorage.getItem('smartEducka:deviceId');
    if (!value) {
      value = `DEV-${uuid('client').replace('client-', '').slice(0, 18).toUpperCase()}`;
      localStorage.setItem('smartEducka:deviceId', value);
    }
    return value;
  }

  function nextProvisionalReceipt(caisseId) {
    const today = new Date().toISOString().slice(0, 10).replace(/-/g, '');
    const key = `smartEducka:receiptSequence:${caisseId}:${today}`;
    const next = Number(localStorage.getItem(key) || '0') + 1;
    localStorage.setItem(key, String(next));
    return `PROV-${caisseId}-${deviceId()}-${today}-${String(next).padStart(4, '0')}`;
  }

  window.SmartEduckaOfflineDB = {
    openDB,
    put,
    putMany,
    getAll,
    pendingOperations,
    pendingCount,
    addToQueue,
    queueEvaluation,
    queueGrades,
    queueAbsences,
    queuePayment,
    markResults,
    storeBootstrap,
    sha256,
    deviceId,
    nextProvisionalReceipt,
    uuid,
    nowIso,
  };
})();
