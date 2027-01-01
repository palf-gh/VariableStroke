/* The numeric loops of variable_stroke_core.py, which holds the same functions
 * in Python: every one here must return exactly what its Python twin returns,
 * to the last bit (tests/test_native.py). So the order of operations follows
 * the Python source, multiply-adds are not fused (see build.sh), and hypot and
 * sum are the ones of CPython, which are more exact than the C library's.
 *
 * Limited API of Python 3.10: one binary for that version and all later ones. */
#define Py_LIMITED_API 0x030A0000
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <math.h>
#include <stdlib.h>

#define EPS 1e-9
typedef struct { double x, y; } P2;

static int exact_sum = 0; /* sum() of floats compensates since Python 3.12 */

/* ---- CPython arithmetic ---- */

static inline double pymin(double a, double b) { return b < a ? b : a; }
static inline double pymax(double a, double b) { return b > a ? b : a; }

static inline double pymod(double x, double y) {
    double m = fmod(x, y);
    if (m) { if ((y < 0) != (m < 0)) m += y; }
    else m = copysign(0.0, y);
    return m;
}

static inline double radians(double x) { return x * (3.14159265358979323846 / 180.0); }

/* math.hypot of two values: vector_norm in CPython's mathmodule.c. */
static double pyhypot(double a, double b) {
    a = fabs(a); b = fabs(b);
    double max = a > b ? a : b;
    if (!isfinite(a) || !isfinite(b)) return hypot(a, b);
    if (max == 0.0) return 0.0;
    int e;
    frexp(max, &e);
    if (e < -1000 || e > 1000) return hypot(a, b);
    double scale = ldexp(1.0, -e), csum = 1.0, frac1 = 0.0, frac2 = 0.0;
    double v[2] = {a, b};
    for (int i = 0; i < 2; i++) {
        double x = v[i] * scale, hi = x * x, lo = fma(x, x, -hi);
        double s = csum + hi;
        frac2 += (csum - s) + hi;
        csum = s;
        frac1 += lo;
    }
    double h = sqrt(csum - 1.0 + (frac1 + frac2));
    double hi = -h * h, lo = fma(-h, h, -hi), s = csum + hi;
    frac2 += (csum - s) + hi;
    csum = s;
    frac1 += lo;
    double x = csum - 1.0 + (frac1 + frac2);
    h += x / (2.0 * h);
    return h / scale;
}

typedef struct { double f, c; int any; } Sum;
static inline void sum_add(Sum *s, double x) {
    if (!s->any) { s->f = 0.0 + x; s->any = 1; return; }
    double t = s->f + x;
    if (exact_sum) s->c += fabs(s->f) >= fabs(x) ? (s->f - t) + x : (x - t) + s->f;
    s->f = t;
}
static inline double sum_end(Sum *s) { return s->c && isfinite(s->c) ? s->f + s->c : s->f; }

/* ---- vectors ---- */

static inline P2 vadd(P2 a, P2 b) { return (P2){a.x + b.x, a.y + b.y}; }
static inline P2 vsub(P2 a, P2 b) { return (P2){a.x - b.x, a.y - b.y}; }
static inline P2 vmul(P2 a, double k) { return (P2){a.x * k, a.y * k}; }
static inline double vlen(P2 a) { return pyhypot(a.x, a.y); }
static inline P2 vunit(P2 a) {
    double d = vlen(a);
    return d > EPS ? (P2){a.x / d, a.y / d} : (P2){1.0, 0.0};
}
static inline double vdot(P2 a, P2 b) { return a.x * b.x + a.y * b.y; }

static inline P2 bezier(const P2 *p, double t) {
    double s = 1 - t, a = s * s * s, b = 3 * s * s * t, c = 3 * s * t * t, d = t * t * t;
    return (P2){(p[0].x * a + p[1].x * b) + (p[2].x * c + p[3].x * d),
                (p[0].y * a + p[1].y * b) + (p[2].y * c + p[3].y * d)};
}
static inline P2 bezier_d(const P2 *p, double t) {
    double s = 1 - t, a = 3 * s * s, b = 6 * s * t, c = 3 * t * t;
    return (P2){((p[1].x - p[0].x) * a + (p[2].x - p[1].x) * b) + (p[3].x - p[2].x) * c,
                ((p[1].y - p[0].y) * a + (p[2].y - p[1].y) * b) + (p[3].y - p[2].y) * c};
}

static double to_segment(P2 p, P2 a, P2 b) {
    double abx = b.x - a.x, aby = b.y - a.y, den = abx * abx + aby * aby;
    double t = den < EPS ? 0.0
        : pymax(0.0, pymin(1.0, ((p.x - a.x) * abx + (p.y - a.y) * aby) / den));
    return pyhypot(p.x - (a.x + abx * t), p.y - (a.y + aby * t));
}

/* ---- Python values ---- */

static int item_double(PyObject *seq, Py_ssize_t i, double *out) {
    PyObject *o;
    if (PyTuple_Check(seq)) { o = PyTuple_GetItem(seq, i); Py_XINCREF(o); }
    else o = PySequence_GetItem(seq, i);
    if (!o) return -1;
    *out = PyFloat_AsDouble(o);
    Py_DECREF(o);
    return *out == -1.0 && PyErr_Occurred() ? -1 : 0;
}
static inline int get2(PyObject *o, P2 *p) {
    return item_double(o, 0, &p->x) < 0 || item_double(o, 1, &p->y) < 0 ? -1 : 0;
}
static inline int num(PyObject *o, double *v) {
    *v = PyFloat_AsDouble(o);
    return *v == -1.0 && PyErr_Occurred() ? -1 : 0;
}
static int getn(PyObject *seq, P2 *out, Py_ssize_t n) {
    for (Py_ssize_t i = 0; i < n; i++) {
        PyObject *o = PySequence_GetItem(seq, i);
        if (!o) return -1;
        int bad = get2(o, out + i);
        Py_DECREF(o);
        if (bad) return -1;
    }
    return 0;
}
/* A new array of the points of `seq`, never NULL without an exception. */
static P2 *points_of(PyObject *seq, Py_ssize_t *n) {
    *n = PySequence_Size(seq);
    if (*n < 0) return NULL;
    P2 *p = malloc((size_t)(*n + 1) * sizeof(P2));
    if (!p) { PyErr_NoMemory(); return NULL; }
    if (getn(seq, p, *n) < 0) { free(p); return NULL; }
    return p;
}
static int doubles_of(PyObject *seq, double *out, Py_ssize_t n) {
    for (Py_ssize_t i = 0; i < n; i++) if (item_double(seq, i, out + i) < 0) return -1;
    return 0;
}

/* A tuple of new references it takes over; NULL if any of them is NULL. */
static PyObject *pack(int n, PyObject **items) {
    PyObject *t = PyTuple_New(n);
    int bad = !t;
    for (int i = 0; i < n; i++) if (!items[i]) bad = 1;
    if (bad) {
        for (int i = 0; i < n; i++) Py_XDECREF(items[i]);
        Py_XDECREF(t);
        return NULL;
    }
    for (int i = 0; i < n; i++) PyTuple_SetItem(t, i, items[i]);
    return t;
}
static PyObject *pair(double x, double y) {
    PyObject *v[2] = {PyFloat_FromDouble(x), PyFloat_FromDouble(y)};
    return pack(2, v);
}
static inline PyObject *point(P2 p) { return pair(p.x, p.y); }

#define ARGS PyObject *self, PyObject *const *a, Py_ssize_t n
#define NEED(k) if (n != (k)) { PyErr_SetString(PyExc_TypeError, "wrong number of arguments"); return NULL; }

/* ---- small functions ---- */

static PyObject *f_unit(ARGS) {
    P2 p; NEED(1)
    return get2(a[0], &p) < 0 ? NULL : point(vunit(p));
}
static PyObject *f_length(ARGS) {
    P2 p; NEED(1)
    return get2(a[0], &p) < 0 ? NULL : PyFloat_FromDouble(vlen(p));
}
static PyObject *f_cubic(ARGS) {
    P2 p[4]; double t; NEED(5)
    for (int i = 0; i < 4; i++) if (get2(a[i], p + i) < 0) return NULL;
    return num(a[4], &t) < 0 ? NULL : point(bezier(p, t));
}
static PyObject *f_cubic_derivative(ARGS) {
    P2 p[4]; double t; NEED(5)
    for (int i = 0; i < 4; i++) if (get2(a[i], p + i) < 0) return NULL;
    return num(a[4], &t) < 0 ? NULL : point(bezier_d(p, t));
}
static PyObject *f_point_segment_distance(ARGS) {
    P2 p[3]; NEED(3)
    for (int i = 0; i < 3; i++) if (get2(a[i], p + i) < 0) return NULL;
    return PyFloat_FromDouble(to_segment(p[0], p[1], p[2]));
}
static PyObject *f_segment_intersection(ARGS) {
    P2 p[4]; NEED(4)
    for (int i = 0; i < 4; i++) if (get2(a[i], p + i) < 0) return NULL;
    P2 r = vsub(p[1], p[0]), s = vsub(p[3], p[2]);
    double den = r.x * s.y - r.y * s.x;
    if (fabs(den) < EPS) Py_RETURN_NONE;
    P2 q = vsub(p[2], p[0]);
    double t = (q.x * s.y - q.y * s.x) / den, u = (q.x * r.y - q.y * r.x) / den;
    if (-EPS <= t && t <= 1 + EPS && -EPS <= u && u <= 1 + EPS) {
        PyObject *v[3] = {point(vadd(p[0], vmul(r, t))), PyFloat_FromDouble(t),
                          PyFloat_FromDouble(u)};
        return pack(3, v);
    }
    Py_RETURN_NONE;
}

/* ---- polylines ---- */

static void nearest_along(const P2 *samples, Py_ssize_t n, const P2 *curve, Py_ssize_t last,
                          Py_ssize_t window, Py_ssize_t *out) {
    Py_ssize_t start = 0;
    for (Py_ssize_t k = 0; k < n; k++) {
        Py_ssize_t best = start, stop = last < start + window ? last : start + window;
        double best_d = INFINITY;
        for (Py_ssize_t i = start; i < stop; i++) {
            double dx = curve[i].x - samples[k].x, dy = curve[i].y - samples[k].y;
            double d = dx * dx + dy * dy;
            if (d < best_d) { best = i; best_d = d; }
        }
        out[k] = best;
        start = best > 4 ? best - 4 : 0;
    }
}

/* Distance from p to the polyline's steps on either side of its point i. */
static double beside(P2 p, const P2 *curve, Py_ssize_t steps, Py_ssize_t i) {
    double d = INFINITY;
    int any = 0;
    for (Py_ssize_t j = i - 1; j <= i; j++) {
        if (j < 0 || j >= steps) continue;
        double e = to_segment(p, curve[j], curve[j + 1]);
        d = any ? pymin(d, e) : e;
        any = 1;
    }
    return d;
}

static PyObject *f_fit_distances(ARGS) {
    P2 c[4], curve[65]; Py_ssize_t m; NEED(2)
    if (getn(a[0], c, 4) < 0) return NULL;
    P2 *s = points_of(a[1], &m);
    if (!s) return NULL;
    Py_ssize_t *near = malloc((size_t)(m + 1) * sizeof *near);
    if (!near) { free(s); return PyErr_NoMemory(); }
    for (int i = 0; i < 65; i++) curve[i] = bezier(c, i / 64.0);
    nearest_along(s, m, curve, 65, 24, near);
    PyObject *v[2] = {PyList_New(m), PyList_New(m)};
    for (Py_ssize_t k = 0; v[0] && v[1] && k < m; k++) {
        PyObject *d = PyFloat_FromDouble(beside(s[k], curve, 64, near[k]));
        PyObject *i = PyLong_FromSsize_t(near[k]);
        if (!d || !i) { Py_XDECREF(d); Py_XDECREF(i); Py_CLEAR(v[0]); break; }
        PyList_SetItem(v[0], k, d);
        PyList_SetItem(v[1], k, i);
    }
    free(s); free(near);
    return pack(2, v);
}

static PyObject *f_curve_distance(ARGS) {
    P2 now[4], curve[33]; Py_ssize_t m; NEED(2)
    if (getn(a[1], now, 4) < 0) return NULL;
    P2 *s = points_of(a[0], &m);
    if (!s) return NULL;
    if (m == 4) { /* a cubic: its points at 1/16 .. 15/16 */
        P2 *t = malloc(15 * sizeof(P2));
        if (!t) { free(s); return PyErr_NoMemory(); }
        for (int i = 1; i < 16; i++) t[i - 1] = bezier(s, i / 16.0);
        free(s); s = t; m = 15;
    }
    Py_ssize_t *near = malloc((size_t)(m + 1) * sizeof *near);
    if (!near) { free(s); return PyErr_NoMemory(); }
    for (int i = 0; i < 33; i++) curve[i] = bezier(now, i / 32.0);
    nearest_along(s, m, curve, 33, 12, near);
    double total = 0.0;
    for (Py_ssize_t k = 0; k < m; k++) total += pow(beside(s[k], curve, 32, near[k]), 2.0);
    free(s); free(near);
    return PyFloat_FromDouble(total);
}

static PyObject *f_nearest_on(ARGS) {
    P2 p, best = {0, 0}; Py_ssize_t m, at = -1; double best_d = 0; NEED(2)
    if (get2(a[1], &p) < 0) return NULL;
    P2 *c = points_of(a[0], &m);
    if (!c) return NULL;
    for (Py_ssize_t i = 0; i + 1 < m; i++) {
        P2 ab = vsub(c[i + 1], c[i]);
        double den = vdot(ab, ab);
        double t = den < EPS ? 0.0 : pymax(0.0, pymin(1.0, vdot(vsub(p, c[i]), ab) / den));
        P2 q = vadd(c[i], vmul(ab, t));
        double d = vlen(vsub(p, q));
        if (at < 0 || d < best_d) { best_d = d; best = q; at = i; }
    }
    free(c);
    if (at < 0) { PyErr_SetString(PyExc_TypeError, "polyline without a step"); return NULL; }
    PyObject *v[2] = {point(best), PyLong_FromSsize_t(at)};
    return pack(2, v);
}

/* _band_score(samples, outward, opposite, thickness, low, high, a, b, swell weight,
 * center weight): see _StrokeBand.score. */
#define BAND 11
static PyObject *f_band_score(ARGS) {
    P2 samples[2][BAND], out[2][BAND], side[2][4], curve[25];
    double thick[2][BAND], opposite[2][BAND], dev[2][BAND], low, high, w_swell, w_center;
    NEED(10)
    for (int k = 0; k < 2; k++) {
        PyObject *v[4];
        int bad = 0;
        for (int i = 0; i < 4; i++) if (!(v[i] = PySequence_GetItem(a[i], k))) bad = 1;
        bad = bad || getn(v[0], samples[k], BAND) < 0 || getn(v[1], out[k], BAND) < 0 ||
            doubles_of(v[2], opposite[k], BAND) < 0 || doubles_of(v[3], thick[k], BAND) < 0;
        for (int i = 0; i < 4; i++) Py_XDECREF(v[i]);
        if (bad || getn(a[6 + k], side[k], 4) < 0) return NULL;
        for (int i = 0; i < BAND; i++) if (!(opposite[k][i] >= 0 && opposite[k][i] < BAND)) {
            PyErr_SetString(PyExc_IndexError, "opposite sample out of range");
            return NULL;
        }
    }
    if (num(a[4], &low) < 0 || num(a[5], &high) < 0 || num(a[8], &w_swell) < 0 ||
        num(a[9], &w_center) < 0) return NULL;
    Sum sum = {0, 0, 0};
    for (int k = 0; k < 2; k++) {
        for (int i = 0; i < 25; i++) curve[i] = bezier(side[k], i / 24.0);
        int start = 0; /* _nearest_walk */
        for (int s = 0; s < BAND; s++) {
            P2 p = samples[k][s], q = {0, 0};
            double best = 0;
            int at = -1, stop = start + 6 < 24 ? start + 6 : 24;
            for (int i = start > 2 ? start - 2 : 0; i < stop; i++) {
                double abx = curve[i + 1].x - curve[i].x, aby = curve[i + 1].y - curve[i].y;
                double den = abx * abx + aby * aby;
                double t = den < EPS ? 0.0 : pymax(0.0, pymin(1.0,
                    ((p.x - curve[i].x) * abx + (p.y - curve[i].y) * aby) / den));
                double qx = curve[i].x + abx * t, qy = curve[i].y + aby * t;
                double d = pow(p.x - qx, 2.0) + pow(p.y - qy, 2.0);
                if (at < 0 || d < best) { best = d; q.x = qx; q.y = qy; at = i; }
            }
            start = at;
            dev[k][s] = (q.x - p.x) * out[k][s].x + (q.y - p.y) * out[k][s].y;
            sum_add(&sum, dev[k][s] * dev[k][s]);
        }
    }
    double total = sum_end(&sum);
    for (int k = 0; k < 2; k++) for (int i = 0; i < BAND; i++) {
        double d = dev[k][i], across = dev[1 - k][(int)opposite[k][i]];
        double now = thick[k][i] + d + across;
        double swell = pymax(0.0, now - high) + pymax(0.0, low - now);
        double shift = (d - across) / 2.0;
        total += w_swell * swell * swell + w_center * shift * shift;
    }
    return PyFloat_FromDouble(total);
}

/* ---- fitting ---- */

static double fit_weights[23][4];

static PyObject *f_refit_far(ARGS) {
    P2 p[4], t; Py_ssize_t m; NEED(3)
    int start = PyObject_IsTrue(a[2]);
    if (start < 0 || getn(a[1], p, 4) < 0) return NULL;
    P2 anchor = start ? p[0] : p[3], handle = start ? p[1] : p[2], other = start ? p[2] : p[1];
    double dx = handle.x - anchor.x, dy = handle.y - anchor.y, reach = pyhypot(dx, dy);
    if (reach < EPS) { Py_INCREF(a[1]); return a[1]; }
    dx = dx / reach; dy = dy / reach;
    double top = 0.0, bottom = 0.0;
    P2 *targets = points_of(a[0], &m);
    if (!targets) return NULL;
    for (Py_ssize_t i = 0; i < 23 && i < m; i++) {
        const double *b = fit_weights[i];
        t = targets[i];
        double w = start ? b[1] : b[2], wo = start ? b[2] : b[1];
        double rx = t.x - (b[0] * p[0].x + b[3] * p[3].x + w * anchor.x + wo * other.x);
        double ry = t.y - (b[0] * p[0].y + b[3] * p[3].y + w * anchor.y + wo * other.y);
        top += w * (rx * dx + ry * dy);
        bottom += w * w;
    }
    free(targets);
    reach = pymin(pymax(top / bottom, 0.0), 3.0 * vlen(vsub(p[3], p[0])));
    PyObject *moved = pair(anchor.x + dx * reach, anchor.y + dy * reach), *v[4];
    for (int i = 0; i < 4; i++)
        v[i] = i == (start ? 1 : 2) ? moved : PySequence_GetItem(a[1], i);
    return pack(4, v);
}

/* _handles(p0, p3, d0, d1, samples, us, chord) */
static PyObject *f_handles(ARGS) {
    P2 p0, p3, d0, d1; double chord; Py_ssize_t m, mu; NEED(7)
    if (get2(a[0], &p0) < 0 || get2(a[1], &p3) < 0 || get2(a[2], &d0) < 0 ||
        get2(a[3], &d1) < 0 || num(a[6], &chord) < 0) return NULL;
    if ((mu = PySequence_Size(a[5])) < 0) return NULL;
    P2 *s = points_of(a[4], &m);
    if (!s) return NULL;
    if (mu < m) m = mu;
    double c00 = 0, c01 = 0, c11 = 0, x0 = 0, x1 = 0;
    for (Py_ssize_t i = 0; i < m; i++) {
        double u;
        if (item_double(a[5], i, &u) < 0) { free(s); return NULL; }
        double v = 1 - u;
        P2 a0 = vmul(d0, 3 * v * v * u), a1 = vmul(d1, -3 * v * u * u);
        P2 r = vsub(s[i], vadd(vmul(p0, v * v * v + 3 * v * v * u),
                               vmul(p3, 3 * v * u * u + u * u * u)));
        c00 += a0.x * a0.x + a0.y * a0.y;
        c01 += a0.x * a1.x + a0.y * a1.y;
        c11 += a1.x * a1.x + a1.y * a1.y;
        x0 += a0.x * r.x + a0.y * r.y;
        x1 += a1.x * r.x + a1.y * r.y;
    }
    free(s);
    double det = c00 * c11 - c01 * c01, alpha = chord / 3.0, beta = alpha;
    if (fabs(det) > EPS) {
        alpha = (x0 * c11 - x1 * c01) / det;
        beta = (c00 * x1 - c01 * x0) / det;
    }
    double limit = pymax(chord, EPS) * 3.0;
    alpha = pymin(pymax(alpha, 0.0), limit);
    beta = pymin(pymax(beta, 0.0), limit);
    Py_INCREF(a[0]); Py_INCREF(a[1]);
    PyObject *v[4] = {a[0], point(vadd(p0, vmul(d0, alpha))),
                      point(vsub(p3, vmul(d1, beta))), a[1]};
    return pack(4, v);
}

/* 1 and the four points of a ('cubic', points), 0 for another kind, -1 on error. */
static int cubic_piece(PyObject *piece, P2 *p) {
    PyObject *kind = PySequence_GetItem(piece, 0);
    if (!kind) return -1;
    int is = PyUnicode_Check(kind) && PyUnicode_CompareWithASCIIString(kind, "cubic") == 0;
    Py_DECREF(kind);
    if (!is) return 0;
    PyObject *points = PySequence_GetItem(piece, 1);
    if (!points) return -1;
    int bad = getn(points, p, 4);
    Py_DECREF(points);
    return bad < 0 ? -1 : 1;
}
static int end_curvatures(const P2 *p, const P2 *q, double *in, double *out) {
    double h_in = vlen(vsub(p[3], p[2])), h_out = vlen(vsub(q[1], q[0]));
    if (h_in < EPS || h_out < EPS) return 0;
    P2 u = vunit(vadd(vsub(p[3], p[2]), vsub(q[1], q[0])));
    double e_in = u.x * (p[1].y - p[3].y) - u.y * (p[1].x - p[3].x);
    double e_out = u.x * (q[2].y - q[0].y) - u.y * (q[2].x - q[0].x);
    if (e_in * e_out <= 0) return 0;
    *in = fabs(e_in) / (h_in * h_in);
    *out = fabs(e_out) / (h_out * h_out);
    return 1;
}
static int tunni(P2 p0, P2 d0, P2 p3, P2 d1, double *a, double *b) {
    double cross = d0.x * d1.y - d0.y * d1.x;
    if (fabs(cross) < 1e-6) return 0;
    P2 w = vsub(p3, p0);
    *a = (w.x * d1.y - w.y * d1.x) / cross;
    *b = (d0.x * w.y - d0.y * w.x) / cross;
    return *a > EPS && *b > EPS;
}
/* The piece with point `at` moved. */
static PyObject *moved_piece(PyObject *piece, int at, P2 to) {
    PyObject *points = PySequence_GetItem(piece, 1), *v[4];
    if (!points) return NULL;
    for (int i = 0; i < 4; i++) v[i] = i == at ? point(to) : PySequence_GetItem(points, i);
    Py_DECREF(points);
    PyObject *w[2] = {PyUnicode_FromString("cubic"), pack(4, v)};
    return pack(2, w);
}
/* _curvature_ratio(incoming, outgoing, ratio, mean) */
static PyObject *f_curvature_ratio(ARGS) {
    P2 p[4], q[4]; double ratio, mean, now0, now1, x, y;
    if (n != 3) NEED(4)
    int k = cubic_piece(a[0], p), l = k > 0 ? cubic_piece(a[1], q) : 0;
    if (k < 0 || l < 0 || num(a[2], &ratio) < 0) return NULL;
    if (!k || !l || !end_curvatures(p, q, &now0, &now1)) {
        Py_INCREF(a[0]); Py_INCREF(a[1]);
        PyObject *v[2] = {a[0], a[1]};
        return pack(2, v);
    }
    if (n == 3 || a[3] == Py_None) mean = sqrt(now0 * now1);
    else if (num(a[3], &mean) < 0) return NULL;
    double goal_in = mean * sqrt(ratio), goal_out = mean / sqrt(ratio);
    double h_in = vlen(vsub(p[3], p[2])), h_out = vlen(vsub(q[1], q[0]));
    double new_in = h_in * pymin(2.0, pymax(0.5, sqrt(now0 / goal_in)));
    double new_out = h_out * pymin(2.0, pymax(0.5, sqrt(now1 / goal_out)));
    P2 d_in = vunit(vsub(p[3], p[2])), d_out = vunit(vsub(q[1], q[0]));
    if (vlen(vsub(p[1], p[0])) > EPS && tunni(p[0], vunit(vsub(p[1], p[0])), p[3], d_in, &x, &y))
        new_in = pymin(new_in, 0.95 * y);
    if (vlen(vsub(q[3], q[2])) > EPS && tunni(q[0], d_out, q[3], vunit(vsub(q[3], q[2])), &x, &y))
        new_out = pymin(new_out, 0.95 * x);
    PyObject *v[2] = {moved_piece(a[0], 2, vsub(p[3], vmul(d_in, new_in))),
                      moved_piece(a[1], 1, vadd(q[0], vmul(d_out, new_out)))};
    return pack(2, v);
}

/* ---- the nib along a segment ---- */

/* nib_edges with a nib already read (_nib); -1 with an exception. */
static int edges_at(P2 p, P2 tangent, const double *nib, P2 *left, P2 *right) {
    double w = nib[0], h = nib[1], o = nib[2], rotation = pymod(nib[3], 180.0);
    if (w <= 0 || h <= 0) {
        PyErr_SetString(PyExc_ValueError, "Width must be positive");
        return -1;
    }
    P2 u = vunit(tangent), m = {-u.y, u.x};
    if (nib[4]) {
        double r = radians(nib[4]), c = cos(r), s = sin(r);
        m = (P2){m.x * c - m.y * s, m.x * s + m.y * c};
    }
    double r = radians(rotation);
    P2 e = {cos(r), sin(r)}, v = {-e.y, e.x}, d = vunit(m);
    double along = d.x * e.x + d.y * e.y, across = d.x * v.x + d.y * v.y;
    P2 support = vmul(d, pyhypot(w / 2.0 * along, h / 2.0 * across));
    *left = vadd(p, vmul(support, 1 + o));
    *right = vsub(p, vmul(support, 1 - o));
    return 0;
}

/* _side_edges(kind, pts, n0, n1, size slopes or None, limits or None, t) */
static PyObject *f_side_edges(ARGS) {
    P2 p[4], at, d, e[2]; double n0[5], n1[5], nib[5], t; NEED(7)
    int line = PyUnicode_CompareWithASCIIString(a[0], "line") == 0;
    if (getn(a[1], p, line ? 2 : 4) < 0 || doubles_of(a[2], n0, 5) < 0 ||
        doubles_of(a[3], n1, 5) < 0 || num(a[6], &t) < 0) return NULL;
    for (int i = 0; i < 3; i++) nib[i] = n0[i] * (1 - t) + n1[i] * t;
    if (a[4] != Py_None) {
        P2 m[2];
        if (getn(a[4], m, 2) < 0) return NULL;
        double cube = pow(t, 3.0);
        double h00 = 2 * cube - 3 * t * t + 1, h10 = cube - 2 * t * t + t;
        double h01 = -2 * cube + 3 * t * t, h11 = cube - t * t;
        for (int i = 0; i < 2; i++)
            nib[i] = pymax(EPS, h00 * n0[i] + h10 * m[i].x + h01 * n1[i] + h11 * m[i].y);
    }
    double turn = pymod(n1[3] - n0[3] + 90.0, 180.0) - 90.0;
    nib[3] = n0[3] + turn * t;
    nib[4] = n0[4] * (1 - t) + n1[4] * t;
    if (line) {
        at = vadd(vmul(p[0], 1 - t), vmul(p[1], t));
        d = vsub(p[1], p[0]);
    } else { /* _derivative */
        at = bezier(p, t);
        d = bezier_d(p, t);
        if (vlen(d) < EPS)
            d = bezier_d(p, pymin(1.0, pymax(0.0, t + (t < 0.5 ? 1e-3 : -1e-3))));
        if (vlen(d) < EPS) d = vsub(p[3], p[0]);
    }
    if (edges_at(at, vunit(d), nib, e, e + 1) < 0) return NULL;
    if (a[5] != Py_None) { /* _limited */
        double limits[3];
        if (doubles_of(a[5], limits, 3) < 0) return NULL;
        double low = limits[0], high = limits[1], weight = limits[2];
        double thickness = vlen(vsub(e[0], e[1]));
        if (!(weight <= 0 || thickness < EPS || (low <= thickness && thickness <= high))) {
            double target = pymin(pymax(thickness, low), high);
            double scale = 1.0 + weight * (target / thickness - 1.0);
            for (int i = 0; i < 2; i++) e[i] = vadd(at, vmul(vsub(e[i], at), scale));
        }
    }
    PyObject *v[2] = {point(e[0]), point(e[1])};
    return pack(2, v);
}

/* ---- settling a ribbon ---- */

#define STEPS 96
typedef struct { const P2 *p; P2 at[STEPS + 1]; char known[STEPS + 1]; } Ribbon;
static P2 ribbon(Ribbon *r, int i) {
    if (!r->known[i]) { r->at[i] = bezier(r->p, i / (double)STEPS); r->known[i] = 1; }
    return r->at[i];
}
static int ribbon_turns(const double *p, int *out) {
    double d0 = p[1] - p[0], d1 = p[2] - p[1], d2 = p[3] - p[2], roots[2];
    int count = 0, found = 0;
    if ((d0 > 0 && d1 > 0 && d2 > 0) || (d0 < 0 && d1 < 0 && d2 < 0)) return 0;
    double a = d0 - 2 * d1 + d2, b = 2 * (d1 - d0), c = d0;
    if (fabs(a) <= 1e-14 * fmax(fmax(fabs(b), fabs(c)), 1.0)) {
        if (b) roots[count++] = -c / b;
    } else {
        double disc = b * b - 4 * a * c;
        if (disc <= 0) return 0;
        double q = -0.5 * (b + copysign(sqrt(disc), b));
        roots[count++] = q / a;
        roots[count++] = c / q;
    }
    for (int k = 0; k < count; k++) {
        if (!(0 < roots[k] && roots[k] < 1)) continue;
        for (int i = (int)(roots[k] * STEPS), end = i + 1; i <= end; i++) {
            int j = 0;
            if (i <= 0 || i >= STEPS) continue;
            while (j < found && out[j] < i) j++;
            if (j < found && out[j] == i) continue;
            for (int m = found++; m > j; m--) out[m] = out[m - 1];
            out[j] = i;
        }
    }
    return found;
}
static int ribbon_hit(Ribbon *r, P2 o, P2 t, P2 nv, double *out) {
    double pr[4];
    int stops[STEPS + 1], count = 0, any = 0;
    for (int i = 0; i < 4; i++) pr[i] = (r->p[i].x - o.x) * t.x + (r->p[i].y - o.y) * t.y;
    if (pr[0] > 0 && pr[1] > 0 && pr[2] > 0 && pr[3] > 0) return 0;
    if (pr[0] < 0 && pr[1] < 0 && pr[2] < 0 && pr[3] < 0) return 0;
    if (!pr[0] && !pr[1] && !pr[2] && !pr[3]) {
        for (; count <= STEPS; count++) stops[count] = count;
    } else {
        stops[0] = 0;
        count = 1 + ribbon_turns(pr, stops + 1);
        stops[count++] = STEPS;
    }
    for (int k = 0; k + 1 < count; k++) {
        int lo = stops[k], hi = stops[k + 1];
        P2 l = ribbon(r, lo), h = ribbon(r, hi);
        double left = (l.x - o.x) * t.x + (l.y - o.y) * t.y;
        double right = (h.x - o.x) * t.x + (h.y - o.y) * t.y;
        if (left * right > 0) continue;
        int increasing = left < right;
        while (hi - lo > 1) {
            int mid = (lo + hi) / 2;
            P2 m = ribbon(r, mid);
            double along = (m.x - o.x) * t.x + (m.y - o.y) * t.y;
            if ((along < 0) == increasing) { lo = mid; l = m; left = along; }
            else { hi = mid; h = m; right = along; }
        }
        double near = (l.x - o.x) * nv.x + (l.y - o.y) * nv.y;
        double far = (h.x - o.x) * nv.x + (h.y - o.y) * nv.y;
        double den = fabs(left) + fabs(right);
        double d = den < 1e-12 ? far : near * (fabs(right) / den) + far * (fabs(left) / den);
        if (!any || fabs(d) < fabs(*out)) { *out = d; any = 1; }
    }
    return any;
}
/* _ribbon_hits(points, targets) */
static PyObject *f_ribbon_hits(ARGS) {
    P2 p[4], v[3]; Ribbon r; NEED(2)
    if (getn(a[0], p, 4) < 0) return NULL;
    Py_ssize_t m = PySequence_Size(a[1]);
    if (m < 0) return NULL;
    r.p = p;
    memset(r.known, 0, sizeof r.known);
    PyObject *hits = PyList_New(m);
    for (Py_ssize_t k = 0; hits && k < m; k++) {
        double hit = 0;
        PyObject *target = PySequence_GetItem(a[1], k), *f;
        int bad = !target || getn(target, v, 3) < 0;
        Py_XDECREF(target);
        if (bad) { Py_DECREF(hits); return NULL; }
        if (!ribbon_hit(&r, v[0], v[1], v[2], &hit)) { Py_DECREF(hits); Py_RETURN_NONE; }
        if (!(f = PyFloat_FromDouble(hit))) { Py_DECREF(hits); return NULL; }
        PyList_SetItem(hits, k, f);
    }
    return hits;
}

#define F(name) {#name, (PyCFunction)(void (*)(void))f##name, METH_FASTCALL, NULL}
#define G(name) {#name, (PyCFunction)(void (*)(void))f_##name, METH_FASTCALL, NULL}
static PyMethodDef methods[] = {
    G(unit), G(length), G(cubic), G(cubic_derivative), F(_point_segment_distance),
    F(_segment_intersection), F(_fit_distances), F(_curve_distance), F(_nearest_on),
    F(_band_score), F(_refit_far), F(_handles), F(_curvature_ratio), F(_side_edges),
    F(_ribbon_hits), {NULL, NULL, 0, NULL}};
static struct PyModuleDef module = {PyModuleDef_HEAD_INIT, "_stroke_native", NULL, -1, methods,
                                    NULL, NULL, NULL, NULL};

PyMODINIT_FUNC PyInit__stroke_native(void) {
    PyObject *version = PySys_GetObject("hexversion"); /* borrowed */
    exact_sum = version && PyLong_AsLong(version) >= 0x030C0000;
    for (int i = 1; i < 24; i++) {
        double u = i / 24.0, v = 1 - u, *w = fit_weights[i - 1];
        w[0] = pow(v, 3.0);
        w[1] = 3 * pow(v, 2.0) * u;
        w[2] = 3 * v * pow(u, 2.0);
        w[3] = pow(u, 3.0);
    }
    return PyModule_Create(&module);
}
