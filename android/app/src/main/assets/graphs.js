'use strict';
// Responsive balance plots. Coordinates, ticks and inspection share one scale.
(function (root) {
  const NS = 'http://www.w3.org/2000/svg';
  const colors = ['#26735e', '#5279bb', '#b27b24', '#a45b86', '#588e95', '#785ab0', '#a45545', '#718b39'];
  const node = (tag, attrs = {}, text) => {
    const n = document.createElementNS(NS, tag);
    Object.entries(attrs).forEach(([key, value]) => n.setAttribute(key, String(value)));
    if (text !== undefined) n.textContent = text;
    return n;
  };
  const html = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  };
  const time = value => Date.parse(String(value).replace(' ', 'T'));
  const stamp = value => {
    const date = new Date(value), pad = n => String(n).padStart(2, '0');
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
  };
  const combined = series => series.combined === true;
  function colorForPair(name, units, pairs = null) {
    if (pairs) {
      const keys = [...new Set(pairs.map(pair => JSON.stringify(pair)))].sort();
      const index = keys.indexOf(JSON.stringify([name, units]));
      if (index >= 0) return colors[index % colors.length];
    }
    let value = 2166136261;
    for (const char of name + '\0' + units) value = Math.imul(value ^ char.charCodeAt(0), 16777619);
    return colors[(value >>> 0) % colors.length];
  }
  function ticks(low, high, count = 5) {
    const raw = (high - low) / Math.max(1, count - 1);
    if (!(raw > 0) || !Number.isFinite(raw)) return [];
    const power = 10 ** Math.floor(Math.log10(raw)), fraction = raw / power;
    const multiple = [1, 2, 2.5, 5, 10].reduce((best, value) => Math.abs(value - fraction) < Math.abs(best - fraction) ? value : best);
    const step = multiple * power;
    const result = [], first = Math.ceil((low - step * 1e-9) / step);
    for (let index = 0; index < 20; index++) {
      const value = Number(((first + index) * step).toPrecision(14));
      if (value > high + step * 1e-9) break;
      if (value < low - step * 1e-9) continue;
      const places = Math.max(0, -Math.floor(Math.log10(step)) + (multiple === 2.5 ? 1 : 0));
      const label = Math.abs(value) >= 1e12 || (value !== 0 && Math.abs(value) < 1e-6)
        ? value.toExponential(Math.min(12, Math.max(0, Math.ceil(Math.log10(Math.abs(value) / step)) + 1))).replace(/\.?0+e/, 'e')
        : new Intl.NumberFormat('en-US', {maximumFractionDigits: Math.min(20, places)}).format(value === 0 ? 0 : value);
      result.push({value, label});
    }
    return result;
  }
  function exactDisplay(raw, formatted) {
    // Preserve familiar grouping/decimal places only when no precision is lost.
    const canonical = value => {
      const match = String(value).replace(/,/g, '').match(/^([+-]?)(\d+)(?:\.(\d*))?$/);
      if (!match) return String(value);
      const whole = match[2].replace(/^0+(?=\d)/, ''), fraction = (match[3] || '').replace(/0+$/, '');
      return (match[1] === '-' && (whole !== '0' || fraction) ? '-' : '') + whole + (fraction ? '.' + fraction : '');
    };
    return canonical(raw) === canonical(formatted) ? formatted : String(raw);
  }
  function visibleValues(series, low, high) {
    const values = [];
    for (const line of series) {
      let before = null;
      for (const point of line.points) {
        if (point.t < low) before = point.value;
        else if (point.t <= high) values.push(point.value);
      }
      if (before !== null) values.push(before);
      // When the viewport is earlier than loaded data, the first balance is the
      // preview until the bridge supplies the new range after the gesture.
      if (!line.points.some(point => point.t <= high) && line.points.length) values.push(line.points[0].value);
    }
    return values;
  }
  function range(values) {
    let low = Infinity, high = -Infinity;
    for (const value of values) { low = Math.min(low, value); high = Math.max(high, value); }
    if (!Number.isFinite(low) || !Number.isFinite(high)) return null;
    const padding = (high - low || Math.abs(high) || 1) * .1;
    const result = [low - padding, high + padding];
    return result.every(Number.isFinite) && result[1] > result[0] ? result : null;
  }
  const dateLabel = (value, span) => {
    if (span < 120000) return stamp(value).slice(11);
    if (span < 172800000) return stamp(value).slice(11, 16);
    return new Date(value).toLocaleDateString('en-US', {month: 'short', day: 'numeric', ...(span > 31536000000 ? {year: 'numeric'} : {})});
  };
  function timeTicks(low, high, count) {
    const span = high - low, raw = span / Math.max(1, count - 1);
    const minimum = span < 120000 ? 1000 : span < 172800000 ? 60000 : 86400000;
    const intervals = [1, 2, 3, 5, 10, 15, 30, 60, 120, 180, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800, 604800, 1209600];
    const step = intervals.map(value => value * 1000).find(value => value >= Math.max(raw, minimum));
    const values = [];
    if (step && step < 86400000) {
      // Align to local hours; UTC offsets need not be a whole number of hours.
      const offset = new Date(low).getTimezoneOffset() * 60000;
      for (let at = Math.ceil((low - offset) / step) * step + offset; at <= high && values.length < 30; at += step) values.push(at);
    } else {
      const date = new Date(low);
      date.setHours(0, 0, 0, 0);
      if (step) {
        const days = step / 86400000;
        const ordinal = Math.floor(Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / 86400000);
        date.setDate(date.getDate() - ((ordinal % days) + days) % days);
        while (date.getTime() < low) date.setDate(date.getDate() + days);
        while (date.getTime() <= high && values.length < 30) { values.push(date.getTime()); date.setDate(date.getDate() + days); }
      } else {
        const monthsNeeded = raw / (365.25 * 86400000 / 12);
        const months = [1, 2, 3, 6, 12, 24, 60, 120].find(value => value >= monthsNeeded) || Math.ceil(monthsNeeded / 120) * 120;
        const total = date.getFullYear() * 12 + date.getMonth();
        date.setDate(1);
        const aligned = Math.floor(total / months) * months;
        date.setFullYear(Math.floor(aligned / 12), aligned % 12, 1);
        while (date.getTime() < low) date.setMonth(date.getMonth() + months);
        while (date.getTime() <= high && values.length < 30) { values.push(date.getTime()); date.setMonth(date.getMonth() + months); }
      }
    }
    return values.length >= 2 ? values : [low, high];
  }
  class FlowGraphs {
    constructor({container, onViewport = () => {}, onInteraction = () => {}, onExpand = () => {}}) {
      this.container = container;
      this.onViewport = onViewport;
      this.onInteraction = onInteraction;
      this.onExpand = onExpand;
      this.wheelActive = false;
      this.interactionActive = false;
      this.cards = [];
      this.viewport = null;
      this.data = null;
      this.pendingData = null;
      this.expanded = false;
      this.expandedUnit = null;
      this.savedScroll = 0;
      this.serial = 0;
      this.wheelTimer = null;
      this.observer = typeof ResizeObserver === 'function' ? new ResizeObserver(() => this.resize()) : null;
      this.observer?.observe(container);
    }
    static colorForPair(name, units, pairs = null) { return colorForPair(name, units, pairs); }
    setExpanded(value) {
      const unit = typeof value === 'string' ? value : value ? this.cards[0]?.unit : null;
      if (unit && !this.expanded) this.savedScroll = this.container.scrollTop;
      const closing = this.expanded && !unit;
      this.expanded = !!unit;
      this.expandedUnit = unit;
      for (const card of this.cards) {
        card.card.hidden = !!unit && card.unit !== unit;
        const label = unit === card.unit ? 'Exit fullscreen' : `Expand ${card.unit} graph`;
        card.expand.setAttribute('aria-label', label);
        card.expand.title = label;
        card.expand.setAttribute('aria-expanded', String(unit === card.unit));
      }
      if (closing) this.container.scrollTop = this.savedScroll;
      else if (unit) this.container.scrollTop = 0;
      this.repaint();
    }
    setData(data, {reset = true} = {}) {
      if (this.cards.some(card => card.points.size)) { this.pendingData = {data, reset}; return; }
      this.pendingData = null;
      this.data = data;
      const low = time(data.start), high = time(data.end);
      if (reset || !this.viewport) this.viewport = high > low ? {low, high} : {low: low - 1000, high: high + 1000};
      const groups = new Map(), pairs = (data.series || []).filter(series => !combined(series)).map(series => [series.name, series.units]);
      for (const series of data.series || []) {
        if (!groups.has(series.units)) groups.set(series.units, []);
        groups.get(series.units).push({...series, color: combined(series) ? '#243c35' : colorForPair(series.name, series.units, pairs),
          points: series.points.map(point => ({t: time(point[0]), value: Number(point[1]), text: exactDisplay(point[1], point[2])}))});
      }
      const signature = JSON.stringify([...groups.keys()]);
      if (signature !== this.signature) {
        this.signature = signature;
        this.cards.forEach(card => this.observer?.unobserve(card.svg));
        this.cards = [...groups].map(([unit, series]) => this.makeCard(unit, series));
        this.container.replaceChildren(...this.cards.map(card => card.card));
      }
      this.cards.forEach(card => { card.series = groups.get(card.unit); this.legend(card); });
      if (this.expandedUnit && !groups.has(this.expandedUnit)) this.onExpand(null);
      this.setExpanded(this.expandedUnit);
      if (!this.cards.length) this.container.replaceChildren(html('div', 'empty', 'Choose accounts and units to graph their balances.'));
      this.repaint();
    }
    makeCard(unit, series) {
      const card = html('div', 'chart');
      const svg = node('svg', {class: 'graph-svg', role: 'img', 'aria-label': `Balances in ${unit}`, preserveAspectRatio: 'none'});
      const layer = node('g'), cursor = node('line', {stroke: '#7c8f84', 'stroke-dasharray': '3 3', visibility: 'hidden'});
      svg.append(layer, cursor);
      const legend = html('div', 'legend'), readout = html('div', 'chart-readout', 'Touch for values. Pinch to zoom. Drag to pan.');
      const expand = html('button', 'graph-fullscreen');
      expand.setAttribute('type', 'button');
      const icon = node('svg', {class: 'ui-icon', viewBox: '0 0 24 24', 'aria-hidden': 'true', fill: 'none', stroke: 'currentColor', 'stroke-width': 1.8, 'stroke-linecap': 'round', 'stroke-linejoin': 'round'});
      icon.append(node('path', {class: 'graph-expand-icon', d: 'M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5'}),
        node('path', {class: 'graph-collapse-icon', d: 'M3 8h5V3m13 5h-5V3M8 21v-5H3m13 5v-5h5'}));
      expand.append(icon);
      expand.onclick = () => this.onExpand(this.expandedUnit === unit ? null : unit);
      card.append(svg, legend, readout, expand);
      const result = {card, svg, layer, cursor, legend, readout, expand, unit, series, points: new Map(), gesture: null, moved: false, clip: 'balance-clip-' + (++this.serial)};
      this.observer?.observe(svg);
      this.events(result);
      return result;
    }
    legend(card) {
      card.legend.replaceChildren(...card.series.map(series => {
        const row = html('span', combined(series) ? 'legend-combined' : 'legend-individual'), dot = html('i');
        dot.style.background = series.color;
        if (combined(series)) dot.className = 'combined-key';
        row.append(dot, document.createTextNode(series.name));
        return row;
      }));
    }
    resize() {
      if (this.viewport && this.data) this.cards.filter(card => !card.card.hidden).forEach(card => this.paint(card, true));
    }
    repaint() {
      if (!this.viewport || !this.data) return;
      this.cards.filter(card => !card.card.hidden).forEach(card => this.paint(card));
    }
    paint(card, preserveInspection = false) {
      const inspecting = preserveInspection && card.cursor.getAttribute('visibility') === 'visible';
      const {svg, layer, series} = card, rect = svg.getBoundingClientRect();
      const width = Math.max(120, rect.width || this.container.clientWidth || 360);
      const height = Math.max(120, rect.height || (this.expanded ? 310 : 300));
      svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
      const {low, high} = this.viewport, extent = range(visibleValues(series, low, high));
      layer.replaceChildren();
      card.cursor.setAttribute('visibility', 'hidden');
      if (!extent) { card.readout.textContent = 'These quantities exceed the display range.'; return; }
      const top = 12, bottom = height - 43;
      const [yLow, yHigh] = extent, axisTicks = ticks(yLow, yHigh, Math.max(4, Math.min(12, Math.round((bottom - top) / 34) + 1)));
      // SVG measures the actual label font. The fallback is only for headless DOM
      // tests or an initially hidden chart, then resize measures again.
      const fontSize = width < 350 ? 9.5 : width < 500 ? 10.5 : 11, span = high - low;
      let textWidth = 0, xLabelWidth = 0;
      for (const tick of axisTicks) {
        const label = node('text', {'font-size': 11}, tick.label);
        layer.append(label);
        textWidth = Math.max(textWidth, typeof label.getComputedTextLength === 'function' ? label.getComputedTextLength() : tick.label.length * 6.2);
      }
      for (const at of [low, (low + high) / 2, high]) {
        const label = node('text', {'font-size': fontSize}, dateLabel(at, span));
        layer.append(label);
        xLabelWidth = Math.max(xLabelWidth, typeof label.getComputedTextLength === 'function' ? label.getComputedTextLength() : label.textContent.length * fontSize * .58);
      }
      layer.replaceChildren();
      const left = Math.min(width * .42, Math.ceil(textWidth) + 29), right = width - Math.max(12, Math.ceil(xLabelWidth / 2) + 4);
      const plotWidth = Math.max(1, right - left), plotHeight = Math.max(1, bottom - top);
      const x = t => left + (t - low) / (high - low) * plotWidth;
      const y = value => bottom - (value - yLow) / (yHigh - yLow) * plotHeight;
      card.scale = {width, height, left, right, top, bottom, x, y, plotWidth};
      const defs = node('defs'), clip = node('clipPath', {id: card.clip});
      clip.append(node('rect', {x: left, y: top, width: plotWidth, height: plotHeight})); defs.append(clip); layer.append(defs);
      layer.append(node('text', {transform: `translate(12 ${(top + bottom) / 2}) rotate(-90)`, 'text-anchor': 'middle', fill: '#68776f', 'font-size': 12, class: 'graph-unit-label'}, card.unit));
      for (const tick of axisTicks) {
        const at = y(tick.value);
        layer.append(node('line', {x1: left, x2: right, y1: at, y2: at, stroke: '#e5ebe4'}),
          node('text', {x: left - 6, y: at + 4, 'text-anchor': 'end', fill: '#68776f', 'font-size': 11, 'data-value': tick.value}, tick.label));
      }
      for (const line of series) {
        let path = '';
        line.points.forEach((point, index) => {
          const px = x(point.t), py = y(point.value);
          if (Number.isFinite(px) && Number.isFinite(py)) path += index ? `H${px}V${py}` : `M${px},${py}`;
        });
        // The endpoint balance continues through the viewport while panning.
        if (path && line.points.at(-1).t < high) path += `H${right}`;
        layer.append(node('path', {d: path, fill: 'none', stroke: line.color, 'stroke-width': combined(line) ? 2.6 : 2.3,
          ...(combined(line) ? {'stroke-dasharray': '7 4'} : {}), 'clip-path': `url(#${card.clip})`, 'data-series': line.name}));
      }
      const tickSpacing = width >= 600 ? Math.max(80, xLabelWidth + 14) : xLabelWidth + 3;
      const xTicks = timeTicks(low, high, Math.max(2, Math.floor(plotWidth / tickSpacing) + 1));
      // Grid lines sit behind the series; labels never extend outside the card.
      const grid = node('g', {class: 'graph-x-grid'});
      layer.insertBefore(grid, layer.querySelector('path'));
      layer.append(node('line', {x1: left, x2: right, y1: bottom, y2: bottom, stroke: '#c5cec4'}));
      for (const at of xTicks) {
        const px = x(at), label = dateLabel(at, span);
        grid.append(node('line', {x1: px, x2: px, y1: top, y2: bottom, stroke: '#edf0eb'}));
        layer.append(node('line', {x1: px, x2: px, y1: bottom, y2: bottom + 4, stroke: '#9ca99f'}),
          node('text', {x: px, y: height - 23, 'text-anchor': 'middle', fill: '#68776f', 'font-size': fontSize, 'data-time': at}, label));
      }
      const firstDay = stamp(low).slice(0, 10), lastDay = stamp(high).slice(0, 10);
      layer.append(node('text', {x: (left + right) / 2, y: height - 6, 'text-anchor': 'middle', fill: '#68776f', 'font-size': 10, class: 'graph-date-context'}, firstDay === lastDay ? firstDay : firstDay + ' - ' + lastDay));
      card.cursor.setAttribute('y1', top); card.cursor.setAttribute('y2', bottom);
      if (inspecting && card.inspectedTime >= low && card.inspectedTime <= high) {
        card.cursor.setAttribute('x1', x(card.inspectedTime)); card.cursor.setAttribute('x2', x(card.inspectedTime));
        card.cursor.setAttribute('visibility', 'visible');
      }
    }
    inspect(card, clientX) {
      if (!card.scale) return;
      const rect = card.svg.getBoundingClientRect(), scale = card.scale;
      const px = (clientX - rect.left) / (rect.width || scale.width) * scale.width;
      const fraction = Math.max(0, Math.min(1, (px - scale.left) / scale.plotWidth));
      const t = Math.round(this.viewport.low + fraction * (this.viewport.high - this.viewport.low));
      card.inspectedTime = t;
      const cx = scale.x(t);
      card.cursor.setAttribute('x1', cx); card.cursor.setAttribute('x2', cx); card.cursor.setAttribute('visibility', 'visible');
      const values = html('div', 'chart-readout-values');
      card.series.forEach(line => {
        let chosen = line.points[0];
        for (const point of line.points) { if (point.t <= t) chosen = point; else break; }
        if (chosen) values.append(html('span', '', `${line.name}: ${chosen.text} ${card.unit}`));
      });
      card.readout.replaceChildren(html('strong', '', stamp(t)), values);
    }
    baseline(card) {
      const points = [...card.points.values()];
      if (!points.length || !card.scale) { card.gesture = null; return; }
      const mid = points.length > 1 ? {x: (points[0].x + points[1].x) / 2, y: (points[0].y + points[1].y) / 2} : points[0];
      card.gesture = {viewport: {...this.viewport}, mid, distance: points.length > 1 ? Math.hypot(points[1].x - points[0].x, points[1].y - points[0].y) : 0,
        rect: card.svg.getBoundingClientRect(), scale: {...card.scale}, scrollTop: this.container.scrollTop, mode: null};
    }
    changeViewport(low, high) {
      const span = high - low;
      if (!Number.isFinite(low) || !Number.isFinite(high) || span < 1000 || low < -8e15 || high > 8e15) return false;
      this.viewport = {low, high}; this.repaint(); return true;
    }
    interaction() {
      const active = this.wheelActive || this.cards.some(card => card.points.size);
      if (active !== this.interactionActive) { this.interactionActive = active; this.onInteraction(active); }
    }
    notifyViewport() {
      const current = this.viewport;
      if (current) this.onViewport({start: stamp(Math.floor(current.low / 1000) * 1000), end: stamp(Math.ceil(current.high / 1000) * 1000)});
    }
    finish(card, event, canceled = false) {
      if (!card.points.has(event.pointerId)) return;
      const didMove = card.moved;
      if (!didMove && !card.scrolled && !canceled) this.inspect(card, event.clientX);
      card.points.delete(event.pointerId);
      if (card.svg.hasPointerCapture?.(event.pointerId)) card.svg.releasePointerCapture?.(event.pointerId);
      this.baseline(card);
      if (card.points.size) return;
      card.moved = false;
      card.scrolled = false;
      // Fresh graph requests follow gesture completion; a stale background
      // response must not replace the just-chosen viewport.
      if (this.pendingData) {
        const pending = this.pendingData; this.pendingData = null;
        this.setData(pending.data, {reset: !didMove && pending.reset});
      }
      this.interaction();
      if (didMove) this.notifyViewport();
    }
    events(card) {
      const svg = card.svg;
      svg.onpointerdown = event => {
        if (event.button != null && event.button !== 0) return;
        event.preventDefault();
        svg.setPointerCapture?.(event.pointerId);
        card.points.set(event.pointerId, {x: event.clientX, y: event.clientY});
        if (card.points.size === 1) this.interaction();
        if (card.points.size === 1) { card.moved = false; card.scrolled = false; this.inspect(card, event.clientX); }
        else card.moved = true;
        this.baseline(card);
      };
      svg.onpointermove = event => {
        if (!card.points.has(event.pointerId)) { if (event.pointerType === 'mouse') this.inspect(card, event.clientX); return; }
        event.preventDefault();
        card.points.set(event.pointerId, {x: event.clientX, y: event.clientY});
        const initial = card.gesture, points = [...card.points.values()];
        if (!initial) return;
        const mid = points.length > 1 ? {x: (points[0].x + points[1].x) / 2, y: (points[0].y + points[1].y) / 2} : points[0];
        if (!card.moved && Math.hypot(mid.x - initial.mid.x, mid.y - initial.mid.y) < 6) return;
        // With several charts, a vertical one-finger swipe reaches the next
        // unit. Horizontal dragging and two-finger pinching keep their meaning.
        if (points.length === 1 && this.cards.length > 1 && !this.expanded) {
          if (!initial.mode) initial.mode = Math.abs(mid.y - initial.mid.y) > Math.abs(mid.x - initial.mid.x) * 1.25 ? 'scroll' : 'pan';
          if (initial.mode === 'scroll') {
            card.scrolled = true;
            this.container.scrollTop = initial.scrollTop - (mid.y - initial.mid.y);
            return;
          }
        }
        card.moved = true;
        const oldSpan = initial.viewport.high - initial.viewport.low;
        const distance = points.length > 1 ? Math.hypot(points[1].x - points[0].x, points[1].y - points[0].y) : 0;
        const span = Math.max(1000, distance > 0 && initial.distance > 0 ? oldSpan * initial.distance / distance : oldSpan);
        const pixels = (initial.rect.width || initial.scale.width) / initial.scale.width;
        const initialFraction = ((initial.mid.x - initial.rect.left) / pixels - initial.scale.left) / initial.scale.plotWidth;
        const currentFraction = ((mid.x - initial.rect.left) / pixels - initial.scale.left) / initial.scale.plotWidth;
        const anchor = initial.viewport.low + initialFraction * oldSpan;
        this.changeViewport(anchor - currentFraction * span, anchor + (1 - currentFraction) * span);
      };
      svg.onpointerup = event => this.finish(card, event);
      svg.onpointercancel = event => this.finish(card, event, true);
      svg.onlostpointercapture = event => { if (card.points.has(event.pointerId)) this.finish(card, event, true); };
      svg.onwheel = event => {
        event.preventDefault();
        if (!card.scale) return;
        if (!this.wheelActive) { this.wheelActive = true; this.interaction(); }
        const rect = svg.getBoundingClientRect(), factor = Math.exp(Math.max(-1, Math.min(1, event.deltaY * .002)));
        const fraction = Math.max(0, Math.min(1, ((event.clientX - rect.left) / (rect.width || card.scale.width) * card.scale.width - card.scale.left) / card.scale.plotWidth));
        const oldSpan = this.viewport.high - this.viewport.low, span = Math.max(1000, oldSpan * factor), anchor = this.viewport.low + oldSpan * fraction;
        this.changeViewport(anchor - span * fraction, anchor + span * (1 - fraction));
        clearTimeout(this.wheelTimer); this.wheelTimer = setTimeout(() => { this.wheelActive = false; this.interaction(); this.notifyViewport(); }, 160);
      };
    }
    destroy() {
      clearTimeout(this.wheelTimer); this.observer?.disconnect();
      if (this.interactionActive) this.onInteraction(false);
      this.interactionActive = false; this.wheelActive = false;
      this.cards = []; this.data = null; this.pendingData = null; this.viewport = null; this.signature = null;
      this.container.replaceChildren();
    }
  }
  FlowGraphs.colors = colors;
  FlowGraphs.ticks = ticks;
  FlowGraphs.dateLabel = dateLabel;
  FlowGraphs.stamp = stamp;
  root.FlowGraphs = FlowGraphs;
})(window);
