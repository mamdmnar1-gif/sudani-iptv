import os

def main():
    app_dir = 'app'
    if not os.path.exists(app_dir):
        print("Project directory not found!")
        return

    # 1. إضافة مكتبة FFmpeg إلى pubspec.yaml
    pubspec_path = os.path.join(app_dir, 'pubspec.yaml')
    if os.path.exists(pubspec_path):
        with open(pubspec_path, 'r', encoding='utf-8') as f: c = f.read()
        if 'ffmpeg_kit_flutter_new' not in c:
            c = c.replace('dependencies:\n  flutter:\n    sdk: flutter', 'dependencies:\n  flutter:\n    sdk: flutter\n  ffmpeg_kit_flutter_new: ^4.6.3')
            with open(pubspec_path, 'w', encoding='utf-8') as f: f.write(c)

    # 2. حذف ملف التسجيل القديم (MpvStreamRecorder)
    old_recorder_path = os.path.join(app_dir, 'lib/core/mpv_stream_recorder.dart')
    if os.path.exists(old_recorder_path):
        os.remove(old_recorder_path)
        print("Deleted old MpvStreamRecorder.")

    # 3. إنشاء ملف FFmpegRecorder الجديد
    ffmpeg_code = """import 'dart:async';
import 'dart:io';
import 'package:ffmpeg_kit_flutter_new/ffmpeg_kit.dart';
import 'package:ffmpeg_kit_flutter_new/return_code.dart';
import 'package:ffmpeg_kit_flutter_new/session.dart';

class FFmpegRecorder {
  final String playlistUrl;
  final String outputPath;
  FFmpegSession? _session;
  DateTime? _startedAt;
  bool _stopped = false;
  bool _fullyStopped = false;

  FFmpegRecorder({required this.playlistUrl, required this.outputPath});

  Duration get elapsed => _startedAt == null ? Duration.zero : DateTime.now().difference(_startedAt!);
  bool get isFullyStopped => _fullyStopped;
  void stop() {
    _stopped = true;
    _session?.cancel();
  }

  Future<void> run() async {
    _startedAt = DateTime.now();
    await File(outputPath).parent.create(recursive: true);

    final command = '-y -i "$playlistUrl" -c copy "$outputPath"';
    _session = await FFmpegKit.executeAsync(command, (session) async {
      // عند انتهاء التسجيل
      final returnCode = await session.getReturnCode();
      if (ReturnCode.isSuccess(returnCode)) {
        print('FFmpeg recording finished successfully.');
      } else {
        print('FFmpeg recording failed with code: \$returnCode');
      }
      _fullyStopped = true;
    });

    while (!_stopped) {
      await Future.delayed(const Duration(seconds: 1));
    }
  }
}
"""
    with open(os.path.join(app_dir, 'lib/core/ffmpeg_recorder.dart'), 'w', encoding='utf-8') as f: f.write(ffmpeg_code)

    # 4. تحديث background_recording_service لاستخدام FFmpegRecorder
    bg_path = os.path.join(app_dir, 'lib/core/background_recording_service.dart')
    if os.path.exists(bg_path):
        with open(bg_path, 'r', encoding='utf-8') as f: c = f.read()
        c = c.replace("import 'mpv_stream_recorder.dart';", "import 'ffmpeg_recorder.dart';")
        c = c.replace('MpvStreamRecorder? _current;', 'FFmpegRecorder? _current;')
        c = c.replace('final recorder = MpvStreamRecorder(', 'final recorder = FFmpegRecorder(')
        with open(bg_path, 'w', encoding='utf-8') as f: f.write(c)

    # 5. تحديث player_screen لاستخدام FFmpegRecorder
    player_path = os.path.join(app_dir, 'lib/features/player/player_screen.dart')
    if os.path.exists(player_path):
        with open(player_path, 'r', encoding='utf-8') as f: c = f.read()
        c = c.replace("import '../../core/mpv_stream_recorder.dart';", "import '../../core/ffmpeg_recorder.dart';")
        # ... أي مراجع أخرى لـ MpvStreamRecorder
        with open(player_path, 'w', encoding='utf-8') as f: f.write(c)

    # 6. إصلاح Gradle (كما فعلنا سابقاً)
    kts_path = os.path.join(app_dir, 'android/app/build.gradle.kts')
    groovy_path = os.path.join(app_dir, 'android/app/build.gradle')
    path = kts_path if os.path.exists(kts_path) else groovy_path
    is_kts = path == kts_path
    
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f: c = f.read()
        if 'coreLibraryDesugaring' not in c:
            if is_kts:
                c = c.replace('android {', 'android {\n    compileOptions {\n        isCoreLibraryDesugaringEnabled = true\n    }')
                c += '\ndependencies {\n    coreLibraryDesugaring("com.android.tools:desugar_jdk_libs:2.1.4")\n}\n'
            else:
                c = c.replace('android {', 'android {\n    compileOptions {\n        coreLibraryDesugaringEnabled true\n    }')
                c += "\ndependencies {\n    coreLibraryDesugaring 'com.android.tools:desugar_jdk_libs:2.1.4'\n}\n"
            with open(path, 'w', encoding='utf-8') as f: f.write(c)

if __name__ == '__main__':
    main()
