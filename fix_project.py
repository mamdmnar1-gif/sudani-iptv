import os

def main():
    app_dir = 'app'
    if not os.path.exists(app_dir):
        print("Project directory not found!")
        return

    # 1. إضافة مكتبة FFmpeg ومكتبة التحديث إلى pubspec.yaml
    pubspec_path = os.path.join(app_dir, 'pubspec.yaml')
    if os.path.exists(pubspec_path):
        with open(pubspec_path, 'r', encoding='utf-8') as f: c = f.read()
        if 'ffmpeg_kit_flutter_new' not in c:
            c = c.replace('dependencies:\n  flutter:\n    sdk: flutter', 'dependencies:\n  flutter:\n    sdk: flutter\n  ffmpeg_kit_flutter_new: ^4.6.3\n  github_release_apk_updater: ^1.0.12')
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

  bool get isRecording => _isRecording;
  String? get recordingChannelId => _recordingChannelId;
  Duration get elapsed => _elapsed;

  void updateFromService() {
    final service = BackgroundRecordingService.instance;
    _isRecording = service.isRecording;
    _recordingChannelId = service.recordingChannelId;
    _elapsed = service.recordingElapsed;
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

    # 4. كتابة background_recording_service بالكامل من الصفر (هذا هو الإصلاح الجذري)
    bg_service_code = """import 'dart:async';
import 'dart:io';
import 'package:shared_preferences/shared_preferences.dart';
import 'ffmpeg_recorder.dart';
import 'recordings_service.dart';
import 'auto_alerts_checker.dart';
import 'recording_manager.dart';

const kLastRecordingFailureKey = 'last_recording_failure_v1';

class BackgroundRecordingService {
  BackgroundRecordingService._();
  static final BackgroundRecordingService instance = BackgroundRecordingService._();

  FFmpegRecorder? _current;
  Timer? _ticker;
  Timer? _alertsTimer;
  bool _finishing = false;

  String? _channelId;
  String? _channelName;
  String? _outputPath;
  int? _startedAtMs;
  int? _maxDurationSeconds;

  final _progressController = StreamController<Map<String, dynamic>?>.broadcast();
  final _stoppedController = StreamController<Map<String, dynamic>?>.broadcast();

  Stream<Map<String, dynamic>?> get progressStream => _progressController.stream;
  Stream<Map<String, dynamic>?> get stoppedStream => _stoppedController.stream;

  bool get isRecording => _current != null;
  String? get recordingChannelId => _current == null ? null : _channelId;
  Duration get recordingElapsed => _current?.elapsed ?? Duration.zero;
  int? get recordingMaxDurationSeconds => _current == null ? null : _maxDurationSeconds;

  Future<void> ensureConfigured() async {}

  Future<void> ensureServiceRunning() async {
    _alertsTimer ??= Timer.periodic(const Duration(minutes: 5), (_) {
      runAutoAlertsCheck().catchError((_) {});
    });
    runAutoAlertsCheck().catchError((_) {});
  }

  Future<void> startRecording({
    required String channelId,
    required String channelName,
    required String playlistUrl,
    required String outputPath,
    int? maxDurationSeconds,
  }) async {
    if (_current != null) await _finishRecording();
    _channelId = channelId;
    _channelName = channelName;
    _outputPath = outputPath;
    _startedAtMs = DateTime.now().millisecondsSinceEpoch;
    _maxDurationSeconds = maxDurationSeconds;

    final recorder = FFmpegRecorder(playlistUrl: playlistUrl, outputPath: outputPath);
    _current = recorder;
    recorder.run().catchError((_) => _finishRecording());

    _ticker?.cancel();
    _ticker = Timer.periodic(const Duration(seconds: 1), (_) {
      try {
        final elapsed = _current?.elapsed ?? Duration.zero;
        RecordingManager.instance.updateFromService();
        _progressController.add({'elapsedSeconds': elapsed.inSeconds, 'channelId': _channelId});
        if (_maxDurationSeconds != null && elapsed.inSeconds >= _maxDurationSeconds!) _finishRecording();
      } catch (_) {}
    });
  }

  Future<bool> stopRecording() => _finishRecording();

  Future<bool> _finishRecording() async {
    if (_finishing) return false;
    _finishing = true;
    bool success = false;
    try {
      _ticker?.cancel();
      _ticker = null;
      final rec = _current;
      if (rec == null) return false;
      
      rec.stop();
      for (int i = 0; i < 50 && !rec.isFullyStopped; i++) {
        await Future.delayed(const Duration(milliseconds: 200));
      }
      await Future.delayed(const Duration(milliseconds: 1000));

      final durationSeconds = _startedAtMs == null ? 0 : ((DateTime.now().millisecondsSinceEpoch - _startedAtMs!) / 1000).round();

      if (_channelName != null && _outputPath != null) {
        try {
          final file = File(_outputPath!);
          final sizeBytes = await file.exists() ? await file.length() : 0;

          if (sizeBytes < 32 * 1024) {
            if (await file.exists()) { try { await file.delete(); } catch (_) {} }
            try {
              final prefs = await SharedPreferences.getInstance();
              await prefs.setString(kLastRecordingFailureKey, 'لم نتمكن من تسجيل محتوى حقيقي من "$_channelName" — قد يكون الخادم يمنع التسجيل.');
            } catch (_) {}
            success = false;
          } else {
            await RecordingsService.instance.add(RecordingItem(
              id: DateTime.now().millisecondsSinceEpoch.toString(),
              channelName: _channelName!,
              filePath: _outputPath!,
              createdAtMs: _startedAtMs ?? DateTime.now().millisecondsSinceEpoch,
              durationSeconds: durationSeconds,
            ));
            success = true;
          }
        } catch (_) { success = false; }
      }
      RecordingManager.instance.updateFromService();
      _stoppedController.add({'channelId': _channelId, 'channelName': _channelName, 'outputPath': _outputPath, 'durationSeconds': durationSeconds, 'success': success});
    } catch (_) {} finally {
      _current = null;
      _finishing = false;
    }
    return success;
  }
}
"""
    with open(os.path.join(app_dir, 'lib/core/background_recording_service.dart'), 'w', encoding='utf-8') as f: f.write(bg_service_code)

    # 5. تحديث player_screen
    player_path = os.path.join(app_dir, 'lib/features/player/player_screen.dart')
    if os.path.exists(player_path):
        with open(player_path, 'r', encoding='utf-8') as f: c = f.read()
        c = c.replace("import '../../core/mpv_stream_recorder.dart';", "import '../../core/ffmpeg_recorder.dart';")
        c = c.replace("import '../../core/recording_duration_picker.dart';", "import '../../core/recording_duration_picker.dart';\nimport '../../core/recording_manager.dart';")
        
        c = c.replace('super.initState();', 'super.initState();\n    RecordingManager.instance.addListener(_onRecordingUpdate);')
        c = c.replace('_startHideTimer();', '_onRecordingUpdate();\n    _startHideTimer();')
        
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
        c = c.replace('super.dispose();', 'RecordingManager.instance.removeListener(_onRecordingUpdate);\n    super.dispose();')
        with open(player_path, 'w', encoding='utf-8') as f: f.write(c)

    # 6. إضافة كود التحديث التلقائي في SplashScreen
    splash_path = os.path.join(app_dir, 'lib/features/splash/splash_screen.dart')
    if os.path.exists(splash_path):
        with open(splash_path, 'r', encoding='utf-8') as f: c = f.read()
        
        imports = "import 'package:github_release_apk_updater/github_release_apk_updater.dart';\nimport 'package:github_release_apk_updater/src/github_api_service.dart';\nimport 'package:github_release_apk_updater/src/apk_downloader_service.dart';\nimport 'package:github_release_apk_updater/src/version_comparator.dart';\n"
        if 'github_release_apk_updater' not in c:
            c = imports + c

        update_logic = """
  Future<void> _checkForUpdates() async {
    final updater = GithubReleaseApkUpdater();
    final apiService = GithubApiService();
    final downloader = ApkDownloaderService();
    final comparator = VersionComparator();

    try {
      final supportedAbis = await updater.getSupportedAbis();
      final release = await apiService.getLatestGithubAPKRelease(
        ownerGithub: 'mamdmarnar1-gif',
        repositoryGithub: 'sudani-iptv',
        apkKeyName: '', 
        supportedAbis: supportedAbis,
      );

      if (release != null) {
        final currentVersion = await updater.getCurrentAppVersion();
        final isNewer = comparator.isNewerVersion(release.version, currentVersion);

        if (isNewer && mounted) {
          showDialog(
            context: context,
            barrierDismissible: false,
            builder: (context) => AlertDialog(
              title: const Text('تحديث متوفر!'),
              content: Text('الإصدار الجديد ${release.version} متاح الآن. هل تريد التحديث؟'),
              actions: [
                TextButton(onPressed: () => Navigator.pop(context), child: const Text('لاحقاً')),
                ElevatedButton(
                  onPressed: () async {
                    Navigator.pop(context);
                    final filePath = await downloader.downloadAPK(release.apkUrl, null, (received, total) {});
                    if (filePath != null) {
                      await updater.installApk(filePath);
                    }
                  },
                  child: const Text('تحديث الآن'),
                ),
              ],
            ),
          );
        }
      }
    } catch (e) {
      print('Update check failed: $e');
    }
  }
"""
        if 'Future<void> _checkForUpdates()' not in c:
            if 'void initState()' in c:
                c = c.replace('super.initState();', 'super.initState();\n    _checkForUpdates();')
                last_brace_index = c.rfind('}')
                c = c[:last_brace_index] + update_logic + c[last_brace_index:]

        with open(splash_path, 'w', encoding='utf-8') as f: f.write(c)

    # 7. إصلاح Gradle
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
