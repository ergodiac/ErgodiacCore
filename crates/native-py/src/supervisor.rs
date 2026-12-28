//! Bind the Linux supervisor to Python.

use std::collections::HashMap;
use std::ffi::OsString;
use std::path::PathBuf;
use std::sync::{Mutex, MutexGuard, PoisonError};
use std::time::Duration;

use ergodiac_native_supervisor::facts::Fact;
use ergodiac_native_supervisor::program::Plan;
use ergodiac_native_supervisor::watch;
use pyo3::exceptions::PyRuntimeError;
use pyo3::prelude::*;

#[derive(FromPyObject)]
struct StartPlan {
    command: Vec<OsString>,
    folder: PathBuf,
    environment: HashMap<OsString, OsString>,
    files: Vec<(OsString, Vec<u8>)>,
    status: Option<OsString>,
    arguments: Vec<OsString>,
    own_session: bool,
    group: Option<PathBuf>,
    memory_bytes: Option<u64>,
    processes: Option<u32>,
}

#[pyclass(frozen, name = "Match", module = "ergodiac.native._native")]
pub(super) struct PyMatch {
    game: Mutex<watch::Match>,
    monitor: watch::Monitor,
}

#[pymethods]
impl PyMatch {
    #[new]
    fn new(py: Python<'_>) -> PyResult<Self> {
        let game = py.detach(watch::Match::new)?;
        Ok(Self {
            monitor: game.monitor(),
            game: Mutex::new(game),
        })
    }

    #[pyo3(signature = (plan, copy = None))]
    fn start(&self, py: Python<'_>, plan: StartPlan, copy: Option<PathBuf>) -> PyResult<PyBot> {
        let plan = Plan {
            command: plan.command,
            folder: plan.folder,
            environment: plan.environment.into_iter().collect(),
            files: plan.files,
            status: plan.status,
            arguments: plan.arguments,
            own_session: plan.own_session,
            group: plan.group,
            memory_bytes: plan.memory_bytes,
            processes: plan.processes,
        };
        // Detaching keeps us on the thread that the bot must end with.
        let bot = py.detach(|| {
            let mut game = self.lock();
            match copy {
                Some(path) => game.start_with_copy(&plan, &path),
                None => game.start(&plan),
            }
        })?;
        Ok(PyBot(bot))
    }

    fn now(&self) -> i64 {
        self.monitor.now()
    }

    fn changes(&self, py: Python<'_>) -> u64 {
        py.detach(|| self.monitor.changes())
    }

    fn wait(&self, py: Python<'_>, seen: u64, until: i64) -> PyResult<()> {
        loop {
            let done = py.detach(|| self.monitor.wait_slice(seen, until));
            py.check_signals()?;
            if done {
                return Ok(());
            }
        }
    }

    fn stop(&self, py: Python<'_>, grace_ms: i64) -> PyResult<(Vec<bool>, Vec<String>)> {
        let grace = Duration::from_millis(grace_ms.try_into().unwrap_or(0));
        let (stopping, errors) = py.detach(|| {
            let mut errors = Vec::new();
            let stopping = self
                .lock()
                .begin_stop(|error| errors.push(error.to_string()));
            (stopping, errors)
        });
        if let Some(stopping) = stopping {
            py.detach(|| {
                let mut signal = Ok(());
                stopping.finish(grace, || {
                    if signal.is_ok() {
                        signal = Python::attach(check_signals);
                    }
                });
                signal
            })?;
        }
        py.check_signals()?;
        py.detach(|| {
            self.lock()
                .stopped()
                .map(|forced| (forced.to_vec(), errors))
        })
        .ok_or_else(|| PyRuntimeError::new_err("the supervisor is already stopping"))
    }
}

impl PyMatch {
    fn lock(&self) -> MutexGuard<'_, watch::Match> {
        self.game.lock().unwrap_or_else(PoisonError::into_inner)
    }
}

fn check_signals(py: Python<'_>) -> PyResult<()> {
    py.check_signals()
}

#[pyclass(frozen, name = "Bot", module = "ergodiac.native._native")]
pub(super) struct PyBot(watch::Bot);

type FactData = (&'static str, i64, Vec<u8>, String, bool);

fn fact_data(fact: Fact) -> FactData {
    (
        fact.kind.as_str(),
        fact.at,
        fact.line,
        fact.detail,
        fact.by_bot,
    )
}

#[pymethods]
impl PyBot {
    #[getter]
    fn started(&self) -> i64 {
        self.0.started
    }

    #[getter]
    fn launched(&self) -> bool {
        self.0.launched
    }

    #[getter]
    fn cpu_ns(&self, py: Python<'_>) -> Option<u64> {
        py.detach(|| self.0.cpu_ns())
    }

    #[pyo3(signature = (data, *, asks = false))]
    fn send(&self, py: Python<'_>, data: Vec<u8>, asks: bool) {
        py.detach(|| self.0.send(data, asks));
    }

    fn poll(&self, py: Python<'_>, deadline: i64) -> Option<FactData> {
        py.detach(|| self.0.poll(deadline)).map(fact_data)
    }

    fn judge_unread(&self, py: Python<'_>, at: i64) -> Option<FactData> {
        py.detach(|| self.0.judge_unread(at)).map(fact_data)
    }

    fn pause(&self, py: Python<'_>) -> PyResult<()> {
        Ok(py.detach(|| self.0.pause())?)
    }

    fn resume(&self, py: Python<'_>) -> PyResult<()> {
        Ok(py.detach(|| self.0.resume())?)
    }

    fn end(&self, py: Python<'_>) {
        py.detach(|| self.0.end());
    }

    fn take_log(&self, py: Python<'_>) -> Vec<u8> {
        py.detach(|| self.0.take_log())
    }
}
