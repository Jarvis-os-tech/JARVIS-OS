use pyo3::exceptions::PyOverflowError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;
use sha2::{Digest, Sha256};

#[pyfunction]
fn query<'py>(
    py: Python<'py>,
    socket: &Bound<'py, PyAny>,
    command: &str,
    check: &Bound<'py, PyAny>,
) -> PyResult<Bound<'py, PyBytes>> {
    // Keep Python's timeout and ownership; never take a raw descriptor from a caller.
    let request = format!("j/{command}");
    socket.call_method1("sendall", (PyBytes::new(py, request.as_bytes()),))?;
    let mut reply = Vec::new();
    loop {
        check.call0()?;
        let data = socket.call_method1("recv", (65536,))?;
        let chunk = data.cast::<PyBytes>()?.as_bytes();
        if chunk.is_empty() {
            return Ok(PyBytes::new(py, &reply));
        }
        if reply.len() + chunk.len() > 2 << 20 {
            return Err(PyOverflowError::new_err("output_too_large"));
        }
        reply.extend_from_slice(chunk);
    }
}

#[pyfunction]
fn desktop_change(events: &[u8]) -> bool {
    events.split(|&b| b == b'\n').any(|event| {
        let name = event.split(|&b| b == b'>').next().unwrap_or_default();
        !matches!(
            name,
            b"" | b"windowtitle" | b"windowtitlev2" | b"activelayout" | b"submap" | b"urgent"
        )
    })
}

#[pyfunction]
fn frame_digest(py: Python<'_>, stream: &Bound<'_, PyAny>, prefix: &[u8]) -> PyResult<String> {
    let mut digest = Sha256::new_with_prefix(prefix);
    loop {
        let data = stream.call_method1("read", (65536,))?;
        let bytes = data.cast::<PyBytes>()?.as_bytes();
        if bytes.is_empty() {
            return Ok(format!("{:x}", digest.finalize()));
        }
        py.detach(|| digest.update(bytes));
    }
}

#[pymodule]
fn jarvis_native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(query, m)?)?;
    m.add_function(wrap_pyfunction!(desktop_change, m)?)?;
    m.add_function(wrap_pyfunction!(frame_digest, m)?)?;
    Ok(())
}
