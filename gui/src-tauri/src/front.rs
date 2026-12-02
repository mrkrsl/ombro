//! "Switch to Helium": bring forward the browser a job or chat is waiting in for you (a CAPTCHA, a
//! step that's yours), by its process id on this Mac. Only when you click it: Ombro never brings a
//! window forward by itself. Elsewhere you switch to it yourself (GNOME doesn't let one app raise another).

#[tauri::command]
pub fn bring_forward(pid: i32) -> Result<(), String> {
    #[cfg(target_os = "macos")]
    {
        use objc2::rc::Retained;
        use objc2::runtime::AnyObject;
        use objc2::{class, msg_send};
        if pid <= 0 {
            return Err("there is no browser window on this computer to switch to".into());
        }
        // NSRunningApplication for the process, then activate it with all its windows, ahead of others.
        let app: Option<Retained<AnyObject>> = unsafe {
            msg_send![class!(NSRunningApplication), runningApplicationWithProcessIdentifier: pid]
        };
        let Some(app) = app else {
            return Err("that browser has closed".into());
        };
        const ALL_WINDOWS_AHEAD: usize = 1 | 2; // ActivateAllWindows | ActivateIgnoringOtherApps
        let ok: bool = unsafe { msg_send![&*app, activateWithOptions: ALL_WINDOWS_AHEAD] };
        if ok {
            Ok(())
        } else {
            Err("the browser could not be brought forward".into())
        }
    }
    #[cfg(not(target_os = "macos"))]
    {
        let _ = pid;
        Err("switch to the browser yourself".into())
    }
}
