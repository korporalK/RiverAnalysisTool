import os
import sys
import subprocess
import json

def run_command(command, description):
    print(f"\n>>> {description}...")
    try:
        # Use shell=True for conda commands on Windows
        process = subprocess.Popen(command, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for line in process.stdout:
            print(line.strip())
        process.wait()
        if process.returncode != 0:
            print(f"Error: Command failed with return code {process.returncode}")
            return False
        return True
    except Exception as e:
        print(f"Error executing command: {e}")
        return False

def get_conda_info():
    try:
        result = subprocess.run(['conda', 'info', '--json'], capture_output=True, text=True, shell=True)
        if result.returncode == 0:
            return json.loads(result.stdout)
    except:
        pass
    return None

def main():
    print("="*60)
    print("River Analysis Toolset: Automated Environment Setup")
    print("="*60)

    target_env = "river_analysis"
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    required_packages = [
        "numpy",
        "scipy",
        "scikit-learn",
        "shapely",
        "pyproj",
        "pandas",
        "pyyaml",
        "requests",
        "matplotlib",
        "seaborn",
        "joblib",
        "networkx",
        "click",
    ]

    # 1. Check if conda is available
    info = get_conda_info()
    if not info:
        print("Error: 'conda' not found. Please run this from the ArcGIS Pro Python Command Prompt.")
        sys.exit(1)

    envs = info.get('envs', [])
    target_exists = any(env.endswith(target_env) for env in envs)

    if target_exists:
        print(f"Environment '{target_env}' already exists.")
    else:
        print(f"Creating environment '{target_env}' by cloning 'arcgispro-py3'...")
        # Note: cloning can take a long time in ArcGIS Pro
        if not run_command(f"conda create --name {target_env} --clone arcgispro-py3 --yes", "Cloning default environment"):
            print("Failed to clone environment.")
            sys.exit(1)

    # 2. Install packages
    # We use conda install -n target_env --channel conda-forge packages
    print(f"\nInstalling required packages in '{target_env}'...")
    packages_str = " ".join(required_packages)
    if not run_command(f"conda install --name {target_env} --channel conda-forge {packages_str} --yes", "Installing packages"):
        print("Failed to install packages.")
        sys.exit(1)

    print(f"\nInstalling river_analysis editable package into '{target_env}'...")
    target_py = None
    for env_path in get_conda_info().get("envs", []):
        if os.path.basename(env_path) == target_env or env_path.endswith(target_env):
            cand = os.path.join(env_path, "python.exe") if os.name == "nt" else os.path.join(env_path, "bin", "python")
            if os.path.exists(cand):
                target_py = cand
                break

    if target_py:
        if not run_command(
            f'"{target_py}" -m pip install -e "{repo_root}" --no-deps --no-build-isolation',
            "Installing river_analysis editable package",
        ):
            print("Warning: Editable pip install failed; RiverAnalysisTools.pyt will still resolve src/ via sys.path.")
        run_command(f'"{target_py}" -m river_analysis doctor', "Running pre-flight doctor check")

    print("\n" + "="*60)
    print("SETUP COMPLETE!")
    print(f"Your environment '{target_env}' is ready.")
    print("\nNext Steps:")
    print(f"1. Open ArcGIS Pro.")
    print(f"2. Go to Project > Package Manager.")
    print(f"3. Switch the Active Environment to '{target_env}'.")
    print(f"4. Restart ArcGIS Pro.")
    print("="*60)

if __name__ == "__main__":
    main()
