//! Turn packed native f64 rows into JSON with no Python number objects.
use pyo3::{exceptions::PyValueError, prelude::*, types::PyBytes};

// Dimensions are deliberately limited to the arrays the viewer uses.
// Empty rows are supported, but an empty input cannot request arbitrary output.
fn render(data: &[u8], cols: Option<usize>) -> Result<Vec<u8>, &'static str> {
    if !data.len().is_multiple_of(8) {
        return Err("expected complete f64 samples");
    }
    let count = data.len() / 8;
    if let Some(width) = cols {
        if width == 0 || !count.is_multiple_of(width) {
            return Err("invalid row width");
        }
    }
    let mut out = Vec::with_capacity(data.len());
    let mut buf = ryu::Buffer::new();
    out.push(b'[');
    for (i, word) in data.as_chunks::<8>().0.iter().enumerate() {
        if i > 0 {
            out.push(b',');
        }
        if cols.is_some_and(|n| i % n == 0) {
            out.push(b'[');
        }
        let value = f64::from_ne_bytes(*word);
        if value.is_finite() {
            out.extend_from_slice(buf.format_finite(value).as_bytes());
        } else {
            out.extend_from_slice(b"null");
        }
        if cols.is_some_and(|n| (i + 1) % n == 0) {
            out.push(b']');
        }
    }
    out.push(b']');
    Ok(out)
}

#[pyfunction]
fn numeric<'py>(
    py: Python<'py>,
    data: &[u8],
    cols: Option<usize>,
) -> PyResult<Bound<'py, PyBytes>> {
    // PyO3 borrows immutable Python bytes for the duration of this call.
    let out = py
        .detach(|| render(data, cols))
        .map_err(PyValueError::new_err)?;
    Ok(PyBytes::new(py, &out))
}

#[pymodule]
fn _robotops_native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(numeric, m)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn boundaries() {
        let raw = [1.25_f64, -0., f64::NAN, f64::INFINITY]
            .map(f64::to_ne_bytes)
            .concat();
        assert_eq!(render(&raw, Some(2)).unwrap(), b"[[1.25,-0.0],[null,null]]");
        assert_eq!(render(&raw, None).unwrap(), b"[1.25,-0.0,null,null]");
        assert_eq!(render(&[], None).unwrap(), b"[]");
        assert!(render(&raw, Some(0)).is_err());
        assert!(render(&raw, Some(3)).is_err());
        assert!(render(&raw[1..], None).is_err());
    }
}
