(() => {
  const el = id => document.getElementById(id);
  const datos = JSON.parse(el('acta-datos').textContent);
  const legalizacion = JSON.parse(el('acta-legalizacion').textContent);
  const firmas = {...datos, firma_legalizacion: legalizacion.firma};
  function pintar(canvas, trazos = []) {
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.lineWidth = 2;
    ctx.lineCap = 'round';
    trazos.forEach(trazo => {
      ctx.beginPath();
      trazo.forEach(([x, y], i) => ctx[i ? 'lineTo' : 'moveTo'](x * canvas.width, y * canvas.height));
      ctx.stroke();
    });
  }
  document.querySelectorAll('[data-lectura]').forEach(n => n.textContent = datos[n.dataset.lectura] || '—');
  document.querySelectorAll('[data-ver-firma]').forEach(n => pintar(n, firmas[n.dataset.verFirma]));
  const form = el('acta-form');
  if (!form) return;
  function enviar(accion, contenido) {
    form.elements.accion.value = accion;
    form.elements.datos.value = JSON.stringify(contenido);
    form.submit();
  }
  const dialog = el('firma-dialog'), canvas = el('firma-lienzo');
  let trazos, actual, destino, boton;
  document.querySelectorAll('[data-firma]').forEach(n => n.onclick = () => {
    boton = n; destino = n.dataset.firma;
    trazos = []; actual = null; pintar(canvas);
    dialog.showModal();
  });
  function punto(e) {
    const r = canvas.getBoundingClientRect();
    const normal = v => Math.round(Math.max(0, Math.min(1, v)) * 10000) / 10000;
    return [normal((e.clientX-r.left)/r.width), normal((e.clientY-r.top)/r.height)];
  }
  canvas.onpointerdown = e => {
    if (actual || trazos.length >= 60) return;
    canvas.setPointerCapture(e.pointerId);
    actual = [punto(e)]; trazos.push(actual);
  };
  canvas.onpointermove = e => {
    if (actual && actual.length < 500) { actual.push(punto(e)); pintar(canvas, trazos); }
  };
  canvas.onpointerup = canvas.onpointercancel = () => { actual = null; };
  el('firma-borrar').onclick = () => { trazos = []; actual = null; pintar(canvas); };
  el('firma-cancelar').onclick = () => dialog.close();
  el('firma-aceptar').onclick = () => {
    const valida = trazos.filter(t => t.some(([x,y]) => x !== t[0][0] || y !== t[0][1]));
    if (!valida.length) return alert('Dibuja la firma antes de confirmar.');
    const identidad = {};
    if (destino === 'legalizar') {
      document.querySelectorAll('[data-legaliza]').forEach(n => identidad[n.dataset.legaliza] = n.value.trim());
      if (Object.values(identidad).some(v => !v)) return alert('Completa nombre, cargo y documento.');
    }
    dialog.close();
    if (destino === 'legalizar') {
      if (confirm('¿Confirmas la legalización definitiva de esta acta?')) enviar('legalizar', {...identidad, firma: valida});
    } else {
      datos[destino] = valida;
      boton.textContent = destino === 'firma_entrega' ? 'Entrega: firmada' : 'Recepción: firmada';
    }
  };
  if (!el('equipos')) return;
  const campos = [...document.querySelectorAll('[data-campo]')];
  campos.forEach(n => n.value = datos[n.dataset.campo] || '');
  function invalidar() {
    delete datos.firma_entrega; delete datos.firma_recibe;
    document.querySelector('[data-firma="firma_entrega"]').textContent = 'Firma quien entrega';
    document.querySelector('[data-firma="firma_recibe"]').textContent = 'Firma quien recibe';
  }
  campos.forEach(n => n.addEventListener('input', invalidar));
  const coordenadas = document.querySelector('[data-campo="coordenadas"]');
  const tomar = el('tomar-ubicacion'), quitar = el('quitar-ubicacion');
  const estado = el('estado-ubicacion');
  tomar.onclick = () => {
    if (!window.isSecureContext || !navigator.geolocation) {
      estado.textContent = 'La ubicación requiere una conexión HTTPS y un navegador compatible.';
      return;
    }
    tomar.disabled = quitar.disabled = true;
    estado.textContent = 'Buscando ubicación…';
    const terminar = mensaje => {
      tomar.disabled = quitar.disabled = false;
      estado.textContent = mensaje;
    };
    navigator.geolocation.getCurrentPosition(({coords}) => {
      const valor = coords.latitude.toFixed(6) + ', ' + coords.longitude.toFixed(6);
      if (coordenadas.value !== valor) {
        coordenadas.value = valor;
        invalidar();
      }
      terminar('Ubicación tomada. Se guardará con el acta.');
    }, error => terminar(error.code === 1
      ? 'Permite el acceso a la ubicación para volver a intentarlo.'
      : 'No se pudo obtener la ubicación. Puedes volver a intentarlo.'),
    {enableHighAccuracy: true, timeout: 15000, maximumAge: 0});
  };
  quitar.onclick = () => {
    if (coordenadas.value) {
      coordenadas.value = '';
      invalidar();
      estado.textContent = 'Ubicación quitada.';
    }
  };
  async function escanear(input) {
    if (!window.BarcodeDetector || !navigator.mediaDevices?.getUserMedia) {
      alert('El escaneo no está disponible en este navegador. Ingresa el serial manualmente.');
      return;
    }
    const d = el('escaner'), video = d.querySelector('video');
    let stream;
    d.showModal();
    try {
      const formatos = (await BarcodeDetector.getSupportedFormats())
        .filter(f => ['qr_code','code_128','code_39','ean_13','data_matrix'].includes(f));
      if (!formatos.length) throw Error();
      const lector = new BarcodeDetector({formats: formatos});
      stream = await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'}}});
      if (!d.open) return;
      video.srcObject = stream;
      await video.play();
      while (d.open) {
        const codigos = await lector.detect(video);
        if (!d.open) break;
        if (codigos.length === 1) {
          const valor = codigos[0].rawValue;
          d.close();
          if (confirm('Código leído: ' + valor + '\n¿Coincide con el serial S/N impreso?')) {
            input.value = valor.slice(0, 160); invalidar();
          }
          break;
        }
        await new Promise(resolve => setTimeout(resolve, 170));
      }
    } catch {
      d.close(); alert('No fue posible usar la cámara. Ingresa el serial manualmente.');
    } finally {
      stream?.getTracks().forEach(t => t.stop());
      video.srcObject = null;
    }
  }
  function agregar(f) {
    const grupo = document.createElement('fieldset');
    grupo.className = 'border rounded p-2 my-2';
    grupo.dataset.tipo = f.tipo;
    const titulo = document.createElement('legend');
    titulo.className = 'h6'; titulo.textContent = f.tipo; grupo.append(titulo);
    for (const [k, nombre] of Object.entries({referencia:'Referencia',serial:'Serial del equipo',serial_interno:'Serial interno (opcional)',ubicacion:'Ubicación',descripcion:'Descripción (obligatoria si no tiene serial del equipo)'})) {
      const label = document.createElement('label'), input = document.createElement('input');
      label.className = 'd-block mb-2'; label.textContent = nombre;
      input.className = 'form-control'; input.maxLength = 160;
      input.dataset.equipo = k; input.value = f[k] || '';
      input.addEventListener('input', invalidar);
      label.append(input); grupo.append(label);
      if (k === 'serial' || k === 'serial_interno') {
        const scan = document.createElement('button');
        scan.className = 'btn btn-sm btn-outline-primary mb-2';
        scan.textContent = 'Escanear serial'; scan.onclick = () => escanear(input);
        grupo.append(scan);
      }
    }
    const quitar = document.createElement('button');
    quitar.className = 'btn btn-sm btn-outline-danger';
    quitar.textContent = 'Quitar unidad';
    quitar.onclick = () => { if (confirm('¿Quitar esta unidad del acta?')) { grupo.remove(); invalidar(); } };
    grupo.append(quitar); el('equipos').append(grupo);
  }
  (datos.equipos || []).forEach(agregar);
  el('agregar-equipo').onclick = () => {
    const cantidad = Number(el('cantidad-equipo').value);
    if (!Number.isInteger(cantidad) || cantidad < 1 || el('equipos').children.length + cantidad > 200) return alert('Ingresa una cantidad válida. Máximo 200 equipos.');
    invalidar();
    for (let i=0;i<cantidad;i++) agregar({tipo:el('tipo-equipo').value});
  };
  function recoger() {
    campos.forEach(n => datos[n.dataset.campo] = n.value.trim());
    datos.equipos = [...el('equipos').children].map(n => ({
      tipo:n.dataset.tipo, ...Object.fromEntries([...n.querySelectorAll('[data-equipo]')].map(i => [i.dataset.equipo, i.value.trim()])),
    }));
  }
  el('borrador').onclick = () => { recoger(); enviar('borrador', datos); };
  el('revisar').onclick = () => {
    recoger();
    const series = ['serial', 'serial_interno'].map(k => datos.equipos.map(f => f[k].toLowerCase()).filter(Boolean));
    if (campos.some(n => !n.value.trim() && n.parentElement.firstChild.textContent.includes('*'))
        || !datos.equipos.length || series.some(s => new Set(s).size !== s.length)
        || datos.equipos.some(f => !f.referencia || !f.ubicacion || (!f.serial && !f.descripcion))
        || !datos.firma_entrega || !datos.firma_recibe) {
      return alert('Completa los datos y las firmas. Cada equipo requiere referencia, ubicación y serial o descripción. No repitas seriales.');
    }
    el('revision-datos').textContent = [
      ...campos.map(n => n.parentElement.firstChild.textContent.trim() + ': ' + n.value),
      ...datos.equipos.map(f => [f.tipo, f.referencia, 'Serial: ' + (f.serial || '—'), 'Interno: ' + (f.serial_interno || '—'), f.ubicacion, f.descripcion].join(' · ')),
      'Firmas de entrega y recepción: registradas',
    ].join('\n');
    el('revision').showModal();
  };
  el('volver').onclick = () => el('revision').close();
  el('finalizar').onclick = () => enviar('finalizar', datos);
})();
