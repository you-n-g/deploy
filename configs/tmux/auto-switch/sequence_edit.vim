" Case-insensitive / search: vim runs with -u NONE here, so nothing sets this
" otherwise. No smartcase -- searches stay insensitive even with a capital.
set ignorecase
setlocal filetype=conf nowrap cursorline
" Load only the syntax this buffer uses before its first draw.
runtime! syntax/conf.vim syntax/conf/*.vim
syntax match AutoSwitchMeta /#.*$/ contains=AutoSwitchSeparator
syntax match AutoSwitchSeparator /|/ containedin=ALL
" The note body is free text, so stop the '#' comment match at the separator
" and let the divider itself stand out -- it is the one line that changes what
" the rest of the buffer means.
syntax match AutoSwitchNoteSep /^---$/
highlight AutoSwitchNoteSep ctermfg=45 cterm=bold guifg=#00d7ff gui=bold
" vim runs with -u NONE here, so the stock CursorLine (a thin underline) is all
" there is to mark where the cursor sits on a wide, densely coloured table. A
" solid background band reads at a glance; cterm=NONE drops the underline.
highlight CursorLine cterm=NONE ctermbg=238 guibg=#444444
highlight AutoSwitchMeta ctermfg=245 cterm=NONE guifg=#8a8a8a gui=NONE
highlight AutoSwitchSeparator ctermfg=45 cterm=bold guifg=#00d7ff gui=bold
highlight AutoSwitchStateRunning ctermfg=110 cterm=NONE guifg=#87afd7 gui=NONE
highlight AutoSwitchStateBackground ctermfg=109 cterm=NONE guifg=#87afaf gui=NONE
highlight AutoSwitchStatePending ctermfg=139 cterm=NONE guifg=#af87af gui=NONE
" Pending with nothing that will release it (no "等 %id", "等完成 %id",
" "等进程", "睡到" reason): it stays parked until someone clears it by hand.
highlight AutoSwitchStatePendingManual ctermfg=97 cterm=bold guifg=#875faf gui=bold
highlight AutoSwitchStateUnread ctermfg=143 cterm=NONE guifg=#afaf5f gui=NONE
highlight AutoSwitchStateWoke ctermfg=179 cterm=bold guifg=#d7af5f gui=bold
highlight AutoSwitchStateIdle ctermfg=245 cterm=NONE guifg=#8a8a8a gui=NONE
highlight AutoSwitchStateDone ctermfg=108 cterm=NONE guifg=#87af87 gui=NONE
" Keep the zebra striping deliberately faint: it should separate adjacent pane
" rows without competing with state, session, cursor, or current-pane colors.
highlight AutoSwitchRowOdd ctermbg=233 guibg=#121212
highlight AutoSwitchRowEven ctermbg=234 guibg=#1c1c1c
highlight AutoSwitchActiveRow ctermbg=238 guibg=#444444
for s:auto_switch_row in range(1, line('$'))
  if getline(s:auto_switch_row) !~# '^%[0-9]\+\s'
    continue
  endif
  let s:auto_switch_row_group = s:auto_switch_row % 2
        \ ? 'AutoSwitchRowOdd' : 'AutoSwitchRowEven'
  call matchadd(s:auto_switch_row_group,
        \ '\%' . s:auto_switch_row . 'l^%[0-9]\+.*$', 5)
endfor
" A match background is drawn over Vim's regular CursorLine regardless of the
" latter's highlight definition, so the active row gets a priority-90 match,
" below the priority-100 current-pane mark. Vim shows only the highest-priority
" match at a position, so that background alone would wipe the state and
" session colours off the row. Each coloured match is therefore repeated for
" the active row at priority 95 in an *Active variant: same foreground, on the
" active row's background (defined after the session colours below).
let s:auto_switch_active_row_matches = []
function! s:AutoSwitchRefreshActiveRow() abort
  for l:id in s:auto_switch_active_row_matches
    silent! call matchdelete(l:id)
  endfor
  let s:auto_switch_active_row_matches = []
  if getline('.') !~# '^%[0-9]\+\s'
    return
  endif
  let l:row = '\%' . line('.') . 'l'
  for l:match in getmatches()
    if l:match.group =~# '^AutoSwitch\%(State\|Session\)' && l:match.group !~# 'Active$'
      call add(s:auto_switch_active_row_matches, matchadd(
            \ l:match.group . 'Active', l:row . '\%(' . l:match.pattern . '\)', 95))
    endif
  endfor
  call add(s:auto_switch_active_row_matches, matchadd(
        \ 'AutoSwitchActiveRow', l:row . '^.*$', 90))
endfunction
augroup AutoSwitchActiveRow
  autocmd! * <buffer>
  autocmd CursorMoved,CursorMovedI <buffer> call <SID>AutoSwitchRefreshActiveRow()
augroup END
" Match the AI-window switcher's ANSI session palette. ctermfg uses the
" corresponding xterm palette indexes; guifg keeps the same normal/bright split.
highlight AutoSwitchSession31 ctermfg=1 cterm=NONE guifg=#cd0000 gui=NONE
highlight AutoSwitchSession32 ctermfg=2 cterm=NONE guifg=#00cd00 gui=NONE
highlight AutoSwitchSession33 ctermfg=3 cterm=NONE guifg=#cdcd00 gui=NONE
highlight AutoSwitchSession34 ctermfg=4 cterm=NONE guifg=#0000ee gui=NONE
highlight AutoSwitchSession35 ctermfg=5 cterm=NONE guifg=#cd00cd gui=NONE
highlight AutoSwitchSession36 ctermfg=6 cterm=NONE guifg=#00cdcd gui=NONE
highlight AutoSwitchSession91 ctermfg=9 cterm=NONE guifg=#ff0000 gui=NONE
highlight AutoSwitchSession92 ctermfg=10 cterm=NONE guifg=#00ff00 gui=NONE
highlight AutoSwitchSession93 ctermfg=11 cterm=NONE guifg=#ffff00 gui=NONE
highlight AutoSwitchSession94 ctermfg=12 cterm=NONE guifg=#5c5cff gui=NONE
highlight AutoSwitchSession95 ctermfg=13 cterm=NONE guifg=#ff00ff gui=NONE
highlight AutoSwitchSession96 ctermfg=14 cterm=NONE guifg=#00ffff gui=NONE
highlight AutoSwitchCurrentPane cterm=bold,reverse gui=bold,reverse
call matchadd('AutoSwitchStateRunning', '|\s*\zsrunning\ze\s*|', 40)
call matchadd('AutoSwitchStateBackground', '|\s*\zsbackground\ze\s*|', 40)
call matchadd('AutoSwitchStateWoke', '|\s*\zsbackground+unread\ze\s*|', 40)
call matchadd('AutoSwitchStatePending', '|\s*\zspending[^|]*\ze\s*|', 40)
call matchadd('AutoSwitchStateUnread', '|\s*\zsunread\ze\s*|', 40)
call matchadd('AutoSwitchStateWoke', '|\s*\zswoke\ze\s*|', 40)
call matchadd('AutoSwitchStateIdle', '|\s*\zsidle\ze\s*|', 40)
call matchadd('AutoSwitchStateDone', '|\s*\zsdone\ze\s*|', 40)
for s:auto_switch_row in range(1, line('$'))
  let s:auto_switch_line = getline(s:auto_switch_row)
  if s:auto_switch_line =~# '^%[0-9]\+\s.*|\s*pending\s*|'
        \ && matchstr(s:auto_switch_line, '[^|]*$') !~# '^\s*\%(等 %\|等完成 %\|等进程 \|睡到 \)'
    call matchadd('AutoSwitchStatePendingManual',
          \ '\%' . s:auto_switch_row . 'l|\s*\zspending\ze\s*|', 41)
  endif
endfor
let s:auto_switch_session_groups = [
      \ 'AutoSwitchSession31', 'AutoSwitchSession32', 'AutoSwitchSession33',
      \ 'AutoSwitchSession34', 'AutoSwitchSession35', 'AutoSwitchSession36',
      \ 'AutoSwitchSession91', 'AutoSwitchSession92', 'AutoSwitchSession93',
      \ 'AutoSwitchSession94', 'AutoSwitchSession95', 'AutoSwitchSession96']
let s:auto_switch_session_group_by_name = {}
for s:auto_switch_line in getline(1, '$')
  let s:auto_switch_session = matchstr(
        \ s:auto_switch_line, '^%[0-9]\+\s\+#\s\+\zs[^:]\+\ze:')
  if empty(s:auto_switch_session) || has_key(
        \ s:auto_switch_session_group_by_name, s:auto_switch_session)
    continue
  endif
  let s:auto_switch_group = s:auto_switch_session_groups[
        \ len(s:auto_switch_session_group_by_name) % len(s:auto_switch_session_groups)]
  let s:auto_switch_session_group_by_name[s:auto_switch_session] = s:auto_switch_group
  let s:auto_switch_literal_session = escape(s:auto_switch_session, '\')
  call matchadd(s:auto_switch_group,
        \ '^%[0-9]\+\s\+#\s\+\zs\V' . s:auto_switch_literal_session . '\m\ze:', 35)
endfor
for s:auto_switch_colour in ['AutoSwitchStateRunning', 'AutoSwitchStateBackground',
      \ 'AutoSwitchStatePending', 'AutoSwitchStatePendingManual', 'AutoSwitchStateUnread', 'AutoSwitchStateWoke',
      \ 'AutoSwitchStateIdle', 'AutoSwitchStateDone']
      \ + s:auto_switch_session_groups
  let s:auto_switch_colour_id = synIDtrans(hlID(s:auto_switch_colour))
  execute 'highlight' s:auto_switch_colour . 'Active'
        \ 'cterm=NONE gui=NONE ctermbg=238 guibg=#444444'
        \ 'ctermfg=' . synIDattr(s:auto_switch_colour_id, 'fg', 'cterm')
        \ 'guifg=' . synIDattr(s:auto_switch_colour_id, 'fg#', 'gui')
endfor
call s:AutoSwitchRefreshActiveRow()
if !empty($TMA_SEQ_FOCUS_PANE)
  call matchadd('AutoSwitchCurrentPane', '^\V' . $TMA_SEQ_FOCUS_PANE . '\m\ze\s', 100)
endif
nnoremap <buffer> q :wq<CR>
let g:auto_switch_selected_pane_file = $TMA_SEQ_SELECTED_FILE
function! AutoSwitchSaveSelectPane() abort
  let l:pane = matchstr(getline('.'), '^\s*\zs%[0-9]\+\ze\>')
  if empty(l:pane)
    echohl ErrorMsg
    echo 'No pane id on current line'
    echohl None
    return
  endif
  call writefile([l:pane], g:auto_switch_selected_pane_file)
  write
  quit
endfunction
nnoremap <buffer> <CR> :call AutoSwitchSaveSelectPane()<CR>

" Tab / Shift-Tab hop between the lines worth landing on: pane rows that are
" not parked. Header comments and blank lines are skipped because only pane
" rows start with a %id, and a pane is parked when the Pending column holds a
" reason -- that column is everything after the final '|', the same split
" parse_edit_comment does.
function! s:AutoSwitchIsPaneLine(lnum) abort
  return getline(a:lnum)[0] ==# '%'
endfunction

function! s:AutoSwitchIsPending(lnum) abort
  let l:line = getline(a:lnum)
  let l:bar = strridx(l:line, '|')
  return l:bar >= 0 && !empty(trim(strpart(l:line, l:bar + 1)))
endfunction

function! s:AutoSwitchHop(direction) abort
  let l:total = line('$')
  let l:lnum = line('.')
  " Walk at most one full pass so a buffer with no landable row terminates;
  " wrapping means the only such row can be the one already under the cursor.
  for l:step in range(1, l:total)
    let l:lnum += a:direction
    if l:lnum < 1
      let l:lnum = l:total
    elseif l:lnum > l:total
      let l:lnum = 1
    endif
    if s:AutoSwitchIsPaneLine(l:lnum) && !s:AutoSwitchIsPending(l:lnum)
      call cursor(l:lnum, 1)
      return
    endif
  endfor
  echohl WarningMsg
  echo 'No non-pending pane line to jump to'
  echohl None
endfunction

nnoremap <buffer> <Tab> :call <SID>AutoSwitchHop(1)<CR>
nnoremap <buffer> <S-Tab> :call <SID>AutoSwitchHop(-1)<CR>

" Alt-j / Alt-k drag the pane row under the cursor one step down / up, so the
" priority order can be adjusted without dd/p. Both ends of the move must be
" pane rows: the rows form one block at the top of the file, and a pane line
" pushed into the header comments or past the note divider would be parsed
" differently or lost.
function! s:AutoSwitchMoveLine(direction) abort
  let l:lnum = line('.')
  let l:target = l:lnum + a:direction
  if !s:AutoSwitchIsPaneLine(l:lnum) || l:target < 1 || l:target > line('$')
        \ || !s:AutoSwitchIsPaneLine(l:target)
    echohl WarningMsg
    echo 'Pane lines can only be reordered among themselves'
    echohl None
    return
  endif
  execute 'move ' . (a:direction > 0 ? '+1' : '-2')
endfunction

" Visual-mode twin: drag the whole selected block. Every selected line and the
" line it moves onto must be pane rows, same as the single-line rule, so a
" selection cannot carry a comment or the note divider into the block or push a
" pane row out of it. The moved block stays selected so the drag can repeat.
function! s:AutoSwitchMoveRange(direction) abort
  let l:top = line("'<")
  let l:bot = line("'>")
  let l:target = a:direction > 0 ? l:bot + a:direction : l:top + a:direction
  let l:ok = l:target >= 1 && l:target <= line('$')
  for l:lnum in range(l:top, l:bot)
    let l:ok = l:ok && s:AutoSwitchIsPaneLine(l:lnum)
  endfor
  let l:ok = l:ok && s:AutoSwitchIsPaneLine(l:target)
  if !l:ok
    echohl WarningMsg
    echo 'Pane lines can only be reordered among themselves'
    echohl None
    normal! gv
    return
  endif
  if a:direction > 0
    execute l:top . ',' . l:bot . "move '>+1"
  else
    execute l:top . ',' . l:bot . "move '<-2"
  endif
  call cursor(l:top + a:direction, 1)
  normal! V
  call cursor(l:bot + a:direction, 1)
endfunction

" Alt-a / Alt-e send the pane row under the cursor to the top / bottom of the
" pane block, for bigger reorders than Alt-j / Alt-k. The cursor keeps its line
" number, so walking down the list and pushing rows away keeps going from the
" row that slid into place.
function! s:AutoSwitchMoveToEdge(direction) abort
  let l:lnum = line('.')
  if !s:AutoSwitchIsPaneLine(l:lnum)
    echohl WarningMsg
    echo 'Pane lines can only be reordered among themselves'
    echohl None
    return
  endif
  let l:edge = l:lnum
  while s:AutoSwitchIsPaneLine(l:edge + a:direction)
    let l:edge += a:direction
  endwhile
  if l:edge == l:lnum
    return
  endif
  execute 'move ' . (a:direction > 0 ? l:edge : l:edge - 1)
  call cursor(l:lnum, 1)
endfunction

" Visual-mode twin of Alt-a / Alt-e: send the whole selected block to the top /
" bottom of the pane block, keeping its order. Same rule as the drag: every
" selected line must be a pane row. The moved block stays selected.
function! s:AutoSwitchMoveRangeToEdge(direction) abort
  let l:top = line("'<")
  let l:bot = line("'>")
  let l:ok = 1
  for l:lnum in range(l:top, l:bot)
    let l:ok = l:ok && s:AutoSwitchIsPaneLine(l:lnum)
  endfor
  if !l:ok
    echohl WarningMsg
    echo 'Pane lines can only be reordered among themselves'
    echohl None
    normal! gv
    return
  endif
  let l:edge = a:direction > 0 ? l:bot : l:top
  while s:AutoSwitchIsPaneLine(l:edge + a:direction)
    let l:edge += a:direction
  endwhile
  let l:size = l:bot - l:top
  if a:direction > 0
    execute l:top . ',' . l:bot . 'move ' . l:edge
    let l:top = l:edge - l:size
  else
    execute l:top . ',' . l:bot . 'move ' . (l:edge - 1)
    let l:top = l:edge
  endif
  call cursor(l:top, 1)
  normal! V
  call cursor(l:top + l:size, 1)
endfunction

" tmux hands Alt-j to the popup as ESC j. Terminal vim does not know that
" byte pair is a Meta key until told; nvim decodes it on its own.
if !has('nvim')
  execute "set <M-j>=\ej"
  execute "set <M-k>=\ek"
  execute "set <M-a>=\ea"
  execute "set <M-e>=\ee"
  set ttimeout ttimeoutlen=50
endif
nnoremap <buffer> <silent> <M-j> :call <SID>AutoSwitchMoveLine(1)<CR>
nnoremap <buffer> <silent> <M-k> :call <SID>AutoSwitchMoveLine(-1)<CR>
xnoremap <buffer> <silent> <M-j> :<C-u>call <SID>AutoSwitchMoveRange(1)<CR>
xnoremap <buffer> <silent> <M-k> :<C-u>call <SID>AutoSwitchMoveRange(-1)<CR>
nnoremap <buffer> <silent> <M-a> :call <SID>AutoSwitchMoveToEdge(-1)<CR>
nnoremap <buffer> <silent> <M-e> :call <SID>AutoSwitchMoveToEdge(1)<CR>
xnoremap <buffer> <silent> <M-a> :<C-u>call <SID>AutoSwitchMoveRangeToEdge(-1)<CR>
xnoremap <buffer> <silent> <M-e> :<C-u>call <SID>AutoSwitchMoveRangeToEdge(1)<CR>
