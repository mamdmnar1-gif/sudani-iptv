import os

def main():
    app_dir = 'app'
    if not os.path.exists(app_dir):
        print("Project directory not found!")
        return

    # 1. إضافة مكتبة FFmpeg
    pubspec_path = os.path.join(app_dir, 'pubspec.yaml')
    if os.path.exists(pubspec_path):
        with open(pubspec_path, 'r', encoding='utf-8') as f: c = f.read()
        if 'ffmpeg_kit_flutter_new' not in c:
            c = c.replace('dependencies:\n  flutter:\n    sdk: flutter', 'dependencies:\n  flutter:\n    sdk: flutter\n  ffmpeg_kit_flutter_new: ^4.6.3')
            with open(pubspec_path, 'w', encoding='utf-8') as f: f.write(c)

    # 2. إنشاء مدير حالة التسجيل (RecordingManager)
    manager_code = """import 'package:flutter/foundation.dart';
import 'background_recording_service.dart';

class RecordingManager extends ChangeNotifier {
  RecordingManager._();
  static final RecordingManager instance = RecordingManager._();

  bool _isRecording = false;
  String? _recordingChannelId;
  Duration _elapsed = Duration.zero;
  String? _lastError;

  bool get isRecording => _isRecording;
  String? get recordingChannelId => _recordingChannelId;
  Duration get elapsed => _elapsed;
  String? get lastError => _lastError;

  void updateFromService() {
    final service = BackgroundRecordingService.instance;
    _isRecording = service.isRecording;
    _recordingChannelId = service.recordingChannelId;
    _elapsed = service.recordingElapsed;
    notifyListeners();
  }

  void setError(String? error) {
    _lastError = error;
    notifyListeners();
  }
}
"""
    with open(os.path.join(app_dir, 'lib/core/recording_manager.dart'), 'w', encoding='utf-8') as f: f.write(manager_code)

    # 3. إنشاء FFmpegRecorder مع الرؤوس الصحيحة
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

    // أمر FFmpeg مع الرؤوس الصحيحة لتجاوز حظر الخادم
    final ua = 'Mozilla/5.0 (Linux; Android 13; Mobile) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36';
    final origin = Uri.parse(playlistUrl).origin;
    final headers = 'Referer: $origin/\\r\\nOrigin: $origin\\r\\n';

    final command = '-y -user_agent "$ua" -headers "$headers" -i "$playlistUrl" -c copy "$outputPath"';
    
    _session = await FFmpegKit.executeAsync(command, (session) async {
      final returnCode = await session.getReturnCode();
      if (ReturnCode.isSuccess(returnCode)) {
        print('FFmpeg recording finished successfully.');
      } else {
        print('FFmpeg recording failed with code: \$returnCode');
        print(await session.getOutput());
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

    # 4. تحديث background_recording_service لاستخدام FFmpegRecorder و RecordingManager
    bg_path = os.path.join(app_dir, 'lib/core/background_recording_service.dart')
    if os.path.exists(bg_path):
        with open(bg_path, 'r', encoding='utf-8') as f: c = f.read()
        c = c.replace("import 'mpv_stream_recorder.dart';", "import 'ffmpeg_recorder.dart';")
        c = c.replace('MpvStreamRecorder? _current;', 'FFmpegRecorder? _current;')
        c = c.replace('final recorder = MpvStreamRecorder(', 'final recorder = FFmpegRecorder(')
        # إضافة استدعاء تحديث المدير عند بدء/إيقاف التسجيل
        c = c.replace('_progressController.add(', 'RecordingManager.instance.updateFromService();\n        _progressController.add(')
        c = c.replace('_stoppedController.add(', 'RecordingManager.instance.updateFromService();\n      _stoppedController.add(')
        with open(bg_path, 'w', encoding='utf-8') as f: f.write(c)

    # 5. تحديث player_screen لاستخدام RecordingManager
    player_path = os.path.join(app_dir, 'lib/features/player/player_screen.dart')
    if os.path.exists(player_path):
        with open(player_path, 'r', encoding='utf-8') as f: c = f.read()
        c = c.replace("import '../../core/mpv_stream_recorder.dart';", "import '../../core/ffmpeg_recorder.dart';")
        c = c.replace("import '../../core/recording_duration_picker.dart';", "import '../../core/recording_duration_picker.dart';\nimport '../../core/recording_manager.dart';")
        
        # استبدال منطق التسجيل القديم بالكامل بالاعتماد على RecordingManager
        c = c.replace('bool _isRecording = false;', 'bool _isRecording = false;')
        # إضافة مستمع للمدير في initState
        c = c.replace('super.initState();', 'super.initState();\n    RecordingManager.instance.addListener(_onRecordingUpdate);')
        c = c.replace('_startHideTimer();', '_onRecordingUpdate();\n    _startHideTimer();')
        
        # دالة تحديث الحالة
        update_func = """
  void _onRecordingUpdate() {
    if (mounted) {
      setState(() {
        _isRecording = RecordingManager.instance.isRecording && RecordingManager.instance.recordingChannelId == widget.channel.id;
        if (_isRecording) _recordingElapsed = RecordingManager.instance.elapsed;
      });
    }
  }
"""
        c = c.replace('  void _startHideTimer() {', update_func + '\n  void _startHideTimer() {')
        
        # إزالة المستمع عند التدمير
        c = c.replace('super.dispose();', 'RecordingManager.instance.removeListener(_onRecordingUpdate);\n    super.dispose();')
        
        with open(player_path, 'w', encoding='utf-8') as f: f.write(c)

    # 6. إصلاح Gradle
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
