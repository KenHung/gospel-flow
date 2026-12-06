(function () {
    var NODE_MAP = {};
    var pills = document.querySelectorAll('#diagramStagePills .diagram-pill');
    var groups = document.querySelectorAll('.diagram-svg .stage-group');
    var nodes = document.querySelectorAll('.diagram-svg .block-node');
    var panels = document.querySelectorAll('.phase-section[data-phase-panel]');
    var firstNodeByPhase = ['P0', 'P1a', 'P2a', 'VERIFY', 'T3'];

    function toQNums(qs) {
        var out = [];
        (qs || []).forEach(function (q) {
            var n = typeof q === 'number' ? q : parseInt(String(q).replace(/^Q/i, ''), 10);
            if (!isNaN(n) && out.indexOf(n) === -1) out.push(n);
        });
        return out;
    }

    function resolveQs(id, defs, seen) {
        seen = seen || {};
        if (seen[id]) return [];
        seen[id] = true;
        var def = defs[id] || {};
        if (def.qs) return def.qs.slice();
        var out = [];
        (def.from || []).forEach(function (ref) {
            out = out.concat(resolveQs(ref, defs, seen));
        });
        return out;
    }

    function buildNodeMap(data) {
        var defs = Object.assign({}, data.premises, data.conclusions);
        var map = {};
        Object.keys(data.diagram || {}).forEach(function (id) {
            var entry = data.diagram[id];
            var base = defs[id] || {};
            var rawQs = entry.qs !== undefined ? entry.qs : resolveQs(id, defs);
            map[id] = {
                phase: entry.phase !== undefined ? entry.phase : base.stage,
                qs: toQNums(rawQs),
                rebut: entry.rebut || false
            };
        });
        return map;
    }

    function syncDiagramLabels(data) {
        var premises = data.premises || {};
        var conclusions = data.conclusions || {};
        nodes.forEach(function (node) {
            var id = node.dataset.node;
            if (premises[id]) {
                var textEl = node.querySelector('text');
                var tspan = textEl && textEl.querySelector('tspan');
                if (textEl && tspan) {
                    while (tspan.nextSibling) textEl.removeChild(tspan.nextSibling);
                    textEl.appendChild(document.createTextNode(premises[id].label));
                }
            } else if (conclusions[id]) {
                var texts = node.querySelectorAll('text');
                if (texts.length >= 2) {
                    texts[1].textContent = conclusions[id].label;
                }
            }
        });
    }

    function clearSpotlights() {
        document.querySelectorAll('.question-row.is-spotlight, .rebuttal-card.is-spotlight, .rebuttal-item.is-spotlight').forEach(function (el) {
            el.classList.remove('is-spotlight');
        });
        document.querySelectorAll('.phase-section.has-q-spotlight, .phase-section.has-rebut-spotlight').forEach(function (el) {
            el.classList.remove('has-q-spotlight', 'has-rebut-spotlight');
        });
    }

    function showPhase(stage) {
        pills.forEach(function (p) {
            p.classList.toggle('is-active', p.dataset.stage === String(stage));
        });
        groups.forEach(function (g) {
            g.classList.toggle('is-dimmed', stage !== 'all' && g.dataset.stageGroup !== String(stage));
        });
        panels.forEach(function (sec) {
            sec.classList.toggle('is-hidden-panel', stage !== 'all' && sec.dataset.phasePanel !== String(stage));
        });
    }

    function selectNode(nodeId, scrollIntoView) {
        var cfg = NODE_MAP[nodeId];
        if (!cfg) return;

        nodes.forEach(function (n) {
            n.classList.toggle('is-selected', n.dataset.node === nodeId);
        });

        showPhase(cfg.phase);
        clearSpotlights();

        var sec = document.getElementById('phase-' + cfg.phase);
        if (!sec) return;

        if (cfg.qs.length > 0) {
            sec.classList.add('has-q-spotlight');
            sec.querySelectorAll('.question-row').forEach(function (row) {
                var badge = row.querySelector('.q-badge');
                if (!badge) return;
                var qNum = Number(badge.textContent.trim());
                if (cfg.qs.indexOf(qNum) !== -1) {
                    row.classList.add('is-spotlight');
                }
            });
        }
        if (cfg.rebut === 'card') {
            var card = sec.querySelector('.rebuttal-card');
            if (card) card.classList.add('is-spotlight');
        } else if (cfg.rebut === 'items') {
            var matched = false;
            sec.querySelectorAll('.rebuttal-item[data-nodes]').forEach(function (item) {
                var list = item.dataset.nodes.trim().split(/\s+/);
                if (list.indexOf(nodeId) !== -1) {
                    item.classList.add('is-spotlight');
                    matched = true;
                }
            });
            if (matched) sec.classList.add('has-rebut-spotlight');
        }

        if (scrollIntoView) {
            sec.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
    }

    pills.forEach(function (pill) {
        pill.addEventListener('click', function () {
            var st = pill.dataset.stage;
            clearSpotlights();
            if (st === 'all') {
                nodes.forEach(function (n) { n.classList.remove('is-selected'); });
                showPhase('all');
            } else {
                selectNode(firstNodeByPhase[Number(st)], false);
            }
        });
    });

    nodes.forEach(function (node) {
        node.addEventListener('click', function () {
            selectNode(node.dataset.node, true);
        });
    });

    fetch('./docs/premises.json')
        .then(function (r) {
            if (!r.ok) throw new Error('HTTP ' + r.status);
            return r.json();
        })
        .then(function (data) {
            NODE_MAP = buildNodeMap(data);
            syncDiagramLabels(data);
            selectNode('P0', false);
        })
        .catch(function (err) {
            console.warn('Failed to load premises.json:', err);
            showPhase(0);
        });
})();
