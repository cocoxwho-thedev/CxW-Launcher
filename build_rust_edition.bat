@echo off
setlocal
cd /d "%~dp0"
if not exist "rust-edition\Cargo.toml" goto :nosub
pushd "%~dp0rust-edition" || goto :err
REM Salinan source tanpa .git: build script mod-host butuh CXW_GAME_BUILD_ID.
if not exist "%~dp0rust-edition\.git" if not defined CXW_GAME_BUILD_ID set CXW_GAME_BUILD_ID=local-source
where cargo >nul 2>nul || goto :missing
cargo build --locked --release -p cxw-rust-game --bin cxw-rust-system -p cxw-rust-prepare --bin cxw-rust-prepare
if errorlevel 1 goto :err
if not exist "target\release\cxw-rust-system.exe" goto :err
if not exist "target\release\cxw-rust-prepare.exe" goto :err
popd
echo CxW Rust System created: rust-edition\target\release\cxw-rust-system.exe (+ cxw-rust-prepare.exe)
exit /b 0

:nosub
echo Submodule rust-edition (cxw-rust-system) is not initialized. Run: git submodule update --init --recursive
exit /b 1

:missing
echo Rust Cargo is required. Install the stable Rust toolchain to build CxW Rust System.
popd
exit /b 1

:err
popd
echo CxW Rust System build failed.
exit /b 1
