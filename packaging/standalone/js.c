/* Runs one JavaScript file for yt-dlp's YouTube solver, with the JavaScriptCore engine that comes with macOS.
 *
 * The code comes from YouTube, so it gets nothing but the language and console.log. There is no module loader and no
 * access to files, programs or the network. yt-dlp has no name for this engine, so it's run as if it were QuickJS, whose
 * command line is the simplest one it knows: "--script FILE", and a version in the output of "--help".
 */
#include <JavaScriptCore/JavaScriptCore.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int print(JSContextRef ctx, JSValueRef value, FILE *out) {
    JSStringRef text = JSValueToStringCopy(ctx, value, NULL);
    if (!text) return 1;
    size_t size = JSStringGetMaximumUTF8CStringSize(text);
    char *utf8 = malloc(size);
    if (utf8) fwrite(utf8, 1, JSStringGetUTF8CString(text, utf8, size) - 1, out);
    JSStringRelease(text);
    free(utf8);
    return !utf8;
}

static JSValueRef console_log(JSContextRef ctx, JSObjectRef function, JSObjectRef self, size_t count,
                              const JSValueRef values[], JSValueRef *error) {
    for (size_t i = 0; i < count; i++) {
        if (i) putchar(' ');
        print(ctx, values[i], stdout);
    }
    putchar('\n');
    return JSValueMakeUndefined(ctx);
}

static JSStringRef read_script(const char *path) {
    FILE *file = fopen(path, "rb");
    if (!file) return NULL;
    JSStringRef script = NULL;
    char *text = NULL;
    long size;
    if (!fseek(file, 0, SEEK_END) && (size = ftell(file)) >= 0 && !fseek(file, 0, SEEK_SET)
        && (text = malloc((size_t)size + 1)) && fread(text, 1, (size_t)size, file) == (size_t)size) {
        text[size] = 0;
        script = JSStringCreateWithUTF8CString(text);
    }
    free(text);
    fclose(file);
    return script;
}

int main(int argc, char **argv) {
    if (argc != 3 || strcmp(argv[1], "--script")) {
        printf("QuickJS-ng version 0.18.0 (command line only, the engine is JavaScriptCore)\nusage: js --script FILE\n");
        return 1;
    }
    JSStringRef script = read_script(argv[2]);
    if (!script) { fprintf(stderr, "Can't read the script.\n"); return 1; }

    JSGlobalContextRef ctx = JSGlobalContextCreate(NULL);
    JSObjectRef global = JSContextGetGlobalObject(ctx), console = JSObjectMake(ctx, NULL, NULL);
    JSStringRef name = JSStringCreateWithUTF8CString("log");
    JSObjectSetProperty(ctx, console, name, JSObjectMakeFunctionWithCallback(ctx, name, console_log), 0, NULL);
    name = JSStringCreateWithUTF8CString("console");
    JSObjectSetProperty(ctx, global, name, console, 0, NULL);

    JSValueRef error = NULL;
    JSEvaluateScript(ctx, script, NULL, NULL, 1, &error);
    if (error) { print(ctx, error, stderr); fputc('\n', stderr); }
    /* The process ends here, so taking the heap apart first would only cost time. */
    int failed = fflush(stdout) || error;
    _exit(failed);
}
