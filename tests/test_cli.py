import pytest
import subprocess
import json
import sys
from pathlib import Path
import shutil
import tempfile
import os

PROJECT_DIR = Path(__file__).parent.parent.resolve()
CLI = str(PROJECT_DIR / "cli.py")
# The CLI keeps its state in ./config.json. Run it in a folder of its own: in the checkout that
# file is the desktop app's prefs (working directory, recents), which the tests must not touch.
CLI_CWD = Path(tempfile.mkdtemp(prefix="fpa-cli-"))

@pytest.fixture
def temp_image_dir(tmp_path):
    """Create a temporary directory with test images."""
    img_dir = tmp_path / "test_images"
    img_dir.mkdir()
    import cv2
    import numpy as np
    for i in range(5):
        img = np.zeros((1080, 1920, 3), dtype=np.uint8)
        cv2.imwrite(str(img_dir / f"image{i:04d}.jpg"), img)
    return img_dir


@pytest.fixture
def initialized_cli(temp_image_dir, tmp_path):
    """Initialize CLI with test images."""
    output_dir = tmp_path / "output"
    # Remove any existing config.json in project dir
    config_file = CLI_CWD / "config.json"
    if config_file.exists():
        config_file.unlink()
    result = subprocess.run(
        [sys.executable, CLI, "init", 
         "--input", str(temp_image_dir),
         "--output", str(output_dir),
         "--json"],
        capture_output=True, text=True,
        cwd=CLI_CWD
    )
    return temp_image_dir, output_dir, result


class TestCLIInit:
    def test_init_valid_folder(self, temp_image_dir, tmp_path):
        """Test init with valid image folder."""
        output_dir = tmp_path / "output"
        result = subprocess.run(
            [sys.executable, CLI, "init", 
             "--input", str(temp_image_dir),
             "--output", str(output_dir),
             "--json"],
            capture_output=True, text=True,
            cwd=CLI_CWD
        )
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert data["total_images"] == 5
    
    def test_init_invalid_folder(self):
        """Test init with non-existent folder."""
        result = subprocess.run(
            [sys.executable, CLI, "init", 
             "--input", "/nonexistent",
             "--json"],
            capture_output=True, text=True,
            cwd=CLI_CWD
        )
        assert result.returncode != 0


class TestCLISetFocal:
    def test_set_focal_valid(self, initialized_cli):
        """Test setting a valid focal point."""
        temp_image_dir, output_dir, _ = initialized_cli
        result = subprocess.run(
            [sys.executable, CLI, "set-focal", 
             "--index", "0", "--x", "500", "--y", "300",
             "--json"],
            capture_output=True, text=True,
            cwd=CLI_CWD
        )
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert data["focal"] == [500, 300]
    
    def test_set_focal_out_of_range(self, initialized_cli):
        """Test setting focal point with invalid index."""
        temp_image_dir, output_dir, _ = initialized_cli
        result = subprocess.run(
            [sys.executable, CLI, "set-focal", 
             "--index", "99", "--x", "500", "--y", "300",
             "--json"],
            capture_output=True, text=True,
            cwd=CLI_CWD
        )
        assert result.returncode != 0


class TestCLINavigate:
    def test_navigate_next(self, initialized_cli):
        """Test navigating to next image."""
        temp_image_dir, output_dir, _ = initialized_cli
        result = subprocess.run(
            [sys.executable, CLI, "navigate", "--next", "--json"],
            capture_output=True, text=True,
            cwd=CLI_CWD
        )
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert data["current_index"] == 1


class TestCLIStatus:
    def test_status_after_init(self, initialized_cli):
        """Test status command returns correct info."""
        temp_image_dir, output_dir, _ = initialized_cli
        result = subprocess.run(
            [sys.executable, CLI, "status", "--json"],
            capture_output=True, text=True,
            cwd=CLI_CWD
        )
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert "current_index" in data
        assert "total_images" in data
        assert data["total_images"] == 5


class TestCLISave:
    def test_save_after_set_focal(self, initialized_cli):
        """Test save command after setting focal point."""
        temp_image_dir, output_dir, _ = initialized_cli
        subprocess.run(
            [sys.executable, CLI, "set-focal", 
             "--index", "0", "--x", "500", "--y", "300"],
            capture_output=True, text=True,
            cwd=CLI_CWD
        )
        result = subprocess.run(
            [sys.executable, CLI, "save", "--json"],
            capture_output=True, text=True,
            cwd=CLI_CWD
        )
        assert result.returncode == 0


class TestCLIListImages:
    def test_list_images(self, initialized_cli):
        """Test listing images."""
        temp_image_dir, output_dir, _ = initialized_cli
        result = subprocess.run(
            [sys.executable, CLI, "list-images", "--json"],
            capture_output=True, text=True,
            cwd=CLI_CWD
        )
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert data["total"] == 5
        assert len(data["images"]) == 5


class TestCLIClearFocal:
    def test_clear_focal_valid(self, initialized_cli):
        """Test clearing a set focal point."""
        temp_image_dir, output_dir, _ = initialized_cli
        subprocess.run(
            [sys.executable, CLI, "set-focal", 
             "--index", "0", "--x", "500", "--y", "300",
             "--json"],
            capture_output=True, text=True,
            cwd=CLI_CWD
        )
        result = subprocess.run(
            [sys.executable, CLI, "clear-focal", 
             "--index", "0", "--json"],
            capture_output=True, text=True,
            cwd=CLI_CWD
        )
        assert result.returncode == 0


class TestCLISkip:
    def test_skip_next(self, initialized_cli):
        """Test skipping current image moves to next."""
        temp_image_dir, output_dir, _ = initialized_cli
        result = subprocess.run(
            [sys.executable, CLI, "skip", "--json"],
            capture_output=True, text=True,
            cwd=CLI_CWD
        )
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert data["current_index"] == 1


class TestCLIStats:
    def test_stats_after_init(self, initialized_cli):
        """Test stats command returns correct counts."""
        temp_image_dir, output_dir, _ = initialized_cli
        result = subprocess.run(
            [sys.executable, CLI, "stats", "--json"],
            capture_output=True, text=True,
            cwd=CLI_CWD
        )
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert data["total"] == 5


class TestCLIGetImage:
    def test_get_current_image(self, initialized_cli):
        """Test getting current image info."""
        temp_image_dir, output_dir, _ = initialized_cli
        result = subprocess.run(
            [sys.executable, CLI, "get-image", 
             "--index", "0", "--json"],
            capture_output=True, text=True,
            cwd=CLI_CWD
        )
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert "index" in data
        assert data["index"] == 0


class TestCLIErrorHandling:
    def test_command_without_init(self, tmp_path):
        """Test running command without initializing first."""
        result = subprocess.run(
            [sys.executable, CLI, "status", "--json"],
            capture_output=True, text=True,
            cwd=str(tmp_path)
        )
        assert result.returncode != 0

    def test_missing_init_args(self):
        """Test init without required --input."""
        result = subprocess.run(
            [sys.executable, CLI, "init", "--json"],
            capture_output=True, text=True,
            cwd=CLI_CWD
        )
        assert result.returncode != 0


class TestCLIExportAndOrder:
    def test_order_and_export_to_output_folder(self, initialized_cli):
        temp_image_dir, output_dir, _ = initialized_cli
        for i in range(5):
            subprocess.run(
                [sys.executable, CLI, "set-focal", "--index", str(i), "--x", "100", "--y", "50", "--json"],
                cwd=CLI_CWD, check=True, capture_output=True,
            )
        result = subprocess.run(
            [sys.executable, CLI, "order", "--indices", "2,0,1,3,4", "--json"],
            capture_output=True, text=True, cwd=CLI_CWD,
        )
        assert result.returncode == 0, result.stderr
        names = json.loads(result.stdout)["order"]
        assert names[0].startswith("image0002")

        dest = output_dir / "export_out"
        result = subprocess.run(
            [sys.executable, CLI, "export", "--orientation", "landscape",
             "--output", str(dest), "--json"],
            capture_output=True, text=True, cwd=CLI_CWD,
        )
        assert result.returncode == 0, result.stderr + result.stdout
        data = json.loads(result.stdout)
        assert data["exported"] == 5
        assert (dest / "0000.jpg").exists()
        assert data["output_folder"] == str(dest)

    def test_preview_can_be_saved(self, initialized_cli, tmp_path):
        """get-image --type preview looked for a file name previews no longer have."""
        dest = tmp_path / "preview.jpg"
        result = subprocess.run(
            [sys.executable, CLI, "get-image", "--index", "1", "--type", "preview", "--save-to", str(dest), "--json"],
            capture_output=True, text=True, cwd=CLI_CWD,
        )
        assert result.returncode == 0, result.stderr
        assert dest.is_file()


def test_init_keeps_the_apps_preferences(temp_image_dir, tmp_path):
    """./focalpoint runs in the app's folder, where config.json is also the app's preferences file."""
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"workdir": "/sets", "recent_workdirs": ["/sets"], "target_width": 1}))
    result = subprocess.run([sys.executable, CLI, "init", "--input", str(temp_image_dir), "--json"],
                            capture_output=True, text=True, cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    saved = json.loads(path.read_text())
    assert saved["workdir"] == "/sets" and saved["recent_workdirs"] == ["/sets"]
    assert saved["input_folder"] == str(temp_image_dir.resolve()) and saved["target_width"] > 1
